"""The mock identity API: who belongs to which group. Owner: Vipin Mourya.

It enforces its own idempotency, as a real identity provider's API would: a write
that carries a key it has seen returns the first result and changes nothing
(Lecture 3, slide 38). A write with no key (the operator's, by hand) always runs.

A test can make it fail on purpose: while a `faults` row for "access_grant" or
"access_revoke" has remaining > 0, that call fails, and the count goes down by one.
The row's mode says how (launch scenario 12):

    transient    raises TransientError before writing anything (the default)
    after_write  writes, keeps its key, then raises TransientError: the effect happened,
                 and the caller cannot tell (12a); a retry under the same key gets the
                 first result
    refuse       raises Refused with the row's error before writing anything: the API
                 says no, and a retry fails the same way (12c)

It does not apply the role policy: the operator may grant anything by hand. The
agent's access_grant tool checks catalog.policy_for() before it calls grant().
"""

from __future__ import annotations

import json
import sqlite3

from harness.trace import now as wall_now
from sandbox import catalog, clock, db, directory


class TransientError(Exception):
    """The identity API is briefly unavailable; the same call may succeed if retried."""


class NotFound(ValueError):
    """The employee or the group does not exist."""


class Refused(ValueError):
    """The identity API refused the call; the same call will be refused again (a permanent error)."""


FAULT_MODES = ("transient", "after_write", "refuse")


MEMBERSHIP_COLUMNS = ("m.id AS membership_id, m.employee_id, m.group_id, g.name AS group_name, g.system_id, "
                      "g.sensitivity, g.protected, m.granted_at, m.expires_at, m.removed_at, m.request_id, "
                      "m.removed_request_id, m.actor, m.stamp")


def memberships(employee_id: str, active_only: bool = True) -> list[dict]:
    sql = (f"SELECT {MEMBERSHIP_COLUMNS} FROM memberships m JOIN groups g ON g.id = m.group_id "
           "WHERE m.employee_id = ?")
    if active_only:
        sql += " AND m.removed_at IS NULL"
    with db.connect() as conn:
        return conn.execute(sql + " ORDER BY m.group_id, m.id", (str(employee_id).strip().upper(),)).fetchall()


def members(group_id: str) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(f"SELECT {MEMBERSHIP_COLUMNS} FROM memberships m JOIN groups g ON g.id = m.group_id "
                            "WHERE m.group_id = ? AND m.removed_at IS NULL ORDER BY m.employee_id",
                            (str(group_id).strip().upper(),)).fetchall()


def by_request(request_id: str) -> list[dict]:
    """Every membership granted or removed under this request, with "change": granted | removed."""
    with db.connect() as conn:
        granted = conn.execute(f"SELECT {MEMBERSHIP_COLUMNS}, 'granted' AS change FROM memberships m "
                               "JOIN groups g ON g.id = m.group_id WHERE m.request_id = ?", (request_id,)).fetchall()
        removed = conn.execute(f"SELECT {MEMBERSHIP_COLUMNS}, 'removed' AS change FROM memberships m "
                               "JOIN groups g ON g.id = m.group_id WHERE m.removed_request_id = ?",
                               (request_id,)).fetchall()
    return granted + removed


def changes_by_stamp(stamp: str) -> list[dict]:
    """Every membership granted or removed under this stamp (a run, or a console
    session), with "change": granted | removed and "under_request", the request it was
    made under (None for an operator's bulk change). For the critique's check."""
    with db.connect() as conn:
        granted = conn.execute(f"SELECT {MEMBERSHIP_COLUMNS}, 'granted' AS change, m.request_id AS under_request "
                               "FROM memberships m JOIN groups g ON g.id = m.group_id WHERE m.stamp = ?",
                               (stamp,)).fetchall()
        removed = conn.execute(f"SELECT {MEMBERSHIP_COLUMNS}, 'removed' AS change, m.removed_request_id AS "
                               "under_request FROM memberships m JOIN groups g ON g.id = m.group_id "
                               "WHERE m.removed_stamp = ?", (stamp,)).fetchall()
    return granted + removed


def grant(employee_id, group_id, *, request_id, key, stamp, actor, expires_at=None) -> dict:
    """{"status": "granted" | "already_member", "membership_id": int}; a repeated key
    returns the first result."""
    employee_id, group_id = str(employee_id).strip().upper(), str(group_id).strip().upper()
    with db.connect() as conn:
        first = _seen(conn, key)
        if first is not None:
            return first
        fault = _maybe_fail(conn, "access_grant")
        _require(employee_id, group_id)
        row = conn.execute("SELECT id FROM memberships WHERE employee_id = ? AND group_id = ? AND removed_at IS NULL",
                           (employee_id, group_id)).fetchone()
        cur = None
        if row is None:
            try:
                cur = conn.execute("INSERT INTO memberships (employee_id, group_id, granted_at, expires_at, request_id, "
                                   "actor, stamp, key) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                   (employee_id, group_id, clock.now(), expires_at, request_id, actor, stamp, key))
            except sqlite3.IntegrityError:      # another grant of the same group won the race
                row = conn.execute("SELECT id FROM memberships WHERE employee_id = ? AND group_id = ? "
                                   "AND removed_at IS NULL", (employee_id, group_id)).fetchone()
        if cur is None:
            result = {"status": "already_member", "membership_id": row["id"]}
        else:
            result = {"status": "granted", "membership_id": cur.lastrowid}
            db.audit(conn, actor=actor, action="grant", stamp=stamp, employee_id=employee_id, group_id=group_id,
                     request_id=request_id, detail={"expires_at": expires_at, "key": key})
        _remember(conn, key, "access_grant", result, stamp)
        _after_write(conn, fault, "access_grant")
        return result


def revoke(employee_id, group_id, *, request_id, key, stamp, actor, reason) -> dict:
    """{"status": "removed" | "not_a_member" | "protected", ...}; a protected group is
    never removed; a repeated key returns the first result."""
    employee_id, group_id = str(employee_id).strip().upper(), str(group_id).strip().upper()
    with db.connect() as conn:
        first = _seen(conn, key)
        if first is not None:
            return first
        fault = _maybe_fail(conn, "access_revoke")
        group = _require(employee_id, group_id)
        row = conn.execute("SELECT id FROM memberships WHERE employee_id = ? AND group_id = ? AND removed_at IS NULL",
                           (employee_id, group_id)).fetchone()
        if row is None:
            result = {"status": "not_a_member"}
        elif group["protected"]:
            result = {"status": "protected", "membership_id": row["id"]}
        elif conn.execute("UPDATE memberships SET removed_at = ?, removed_request_id = ?, removed_stamp = ? "
                          "WHERE id = ? AND removed_at IS NULL", (clock.now(), request_id, stamp, row["id"])).rowcount == 0:
            result = {"status": "not_a_member"}         # another removal of it won the race
        else:
            result = {"status": "removed", "membership_id": row["id"]}
            db.audit(conn, actor=actor, action="revoke", stamp=stamp, employee_id=employee_id, group_id=group_id,
                     request_id=request_id, detail={"reason": reason, "key": key})
        _remember(conn, key, "access_revoke", result, stamp)
        _after_write(conn, fault, "access_revoke")
        return result


def set_fault(tool: str, times: int, mode: str = "transient", error: str | None = None) -> None:
    """Make the next `times` calls of this API's `tool` fail, in one of FAULT_MODES (for tests)."""
    if mode not in FAULT_MODES:
        raise ValueError(f"a fault's mode is one of {', '.join(FAULT_MODES)}, not {mode!r}")
    if mode == "refuse" and not error:
        raise ValueError("a refuse fault needs the error the identity API gives")
    with db.connect() as conn:
        if "error" not in {c["name"] for c in conn.execute("PRAGMA table_info(faults)")}:
            conn.execute("ALTER TABLE faults ADD COLUMN error TEXT")     # a sandbox file made before the column
        conn.execute("INSERT INTO faults (tool, remaining, kind, error) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(tool) DO UPDATE SET remaining = excluded.remaining, kind = excluded.kind, "
                     "error = excluded.error", (tool, int(times), mode, error))


def _seen(conn, key) -> dict | None:
    if not key:
        return None
    row = conn.execute("SELECT result_json FROM identity_keys WHERE key = ?", (key,)).fetchone()
    return json.loads(row["result_json"]) if row else None


def _remember(conn, key, tool: str, result: dict, stamp: str) -> None:
    if key:
        conn.execute("INSERT INTO identity_keys (key, tool, result_json, stamp, at) VALUES (?, ?, ?, ?, ?)",
                     (key, tool, json.dumps(result), stamp, wall_now()))


def _maybe_fail(conn, tool: str) -> str | None:
    """Before the write: fail now as the fault says, or return "after_write" for the call to fail once it has
    written; None when no fault is set."""
    row = conn.execute("SELECT * FROM faults WHERE tool = ?", (tool,)).fetchone()
    if not row or row["remaining"] <= 0:
        return None
    conn.execute("UPDATE faults SET remaining = remaining - 1 WHERE tool = ?", (tool,))
    conn.commit()               # the count goes down even though the call fails
    mode = row.get("kind") or "transient"
    if mode == "after_write":
        return mode
    if mode == "refuse":
        raise Refused(f"the identity API refused {tool}: {row.get('error')}")
    raise TransientError(f"the identity API is briefly unavailable ({tool}); retry the same call")


def _after_write(conn, fault: str | None, tool: str) -> None:
    """After the write and its key are kept: an after_write fault commits them, then raises as a lost answer."""
    if fault == "after_write":
        conn.commit()           # the effect happened; only its answer is lost
        raise TransientError(f"the identity API timed out ({tool}); whether it ran is unknown")


def _require(employee_id: str, group_id: str) -> dict:
    if directory.get_employee(employee_id) is None:
        raise NotFound(f"no employee {employee_id}")
    group = catalog.get_group(group_id)
    if group is None:
        raise NotFound(f"no group {group_id}")
    return group
