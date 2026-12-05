"""What untrusted input each run has read, recorded by our code, never taken from what the model says.

Owner: Vipin Mourya.

A run reads words a stranger wrote in two ways:

    a tool result     requests_get and requests_list_today carry a request's text, written by
                      whoever sent it. The registry notes each one after the call
                      (from_result), so the model cannot leave one out.
    its own input     the request its caller puts in the model's context (<request ...
                      trust="untrusted">), or a stranger's reply on a thread. The registry
                      never sees these, so the code that puts them in the context notes
                      them with note(), before the model call that reads them:

                          provenance.note(session_id, run_key, "request", request_id, via="input")
                          provenance.note(session_id, run_key, "thread", thread_id, via="input")

Each record is {source, id, via}: `source` is one of SOURCES, `id` is the record it came
from (a request ID, a thread ID, a memory record's ID), and `via` is the tool, or "input",
that brought it in. The store is state_dir()/provenance.sqlite3, kept by run (its run key,
or its session until a caller sets one), so a run resumed after a restart still knows what
it read. A sandbox reset clears it (sandbox/seed.py: AGENT_STORES).

The registry puts the run's records on CallContext.untrusted before the hook runs, for a
mitigation (policy/mitigations.py) and the memory write (agent/memory.py) to read there; neither
reads it yet (the memory hardening is Aman's, and the mitigations scope by the request's case).
If the store cannot be read, the call carries one record with source "unknown": a run
whose reading is unknown is treated as one that read untrusted input (failing closed).

Each source a run reads for the first time also leaves an `untrusted_read` line in the
session's trace. That gives the first hour's scope query: every run that read a given
source, by source and not by user (runs_that_read), and with every write those runs made
(scope).

A memory record a run's call was given is noted too, by agent/context.py when it puts the
record in the call (source "memory", the record's ID, via "context"), so the scope query
finds every run a record reached: `scope("memory", "M1")` (game day round 1, finding 4).
Memory is our own store, not a stranger's words, so read() and for_call() leave these out
unless asked (memory=True), and they leave no `untrusted_read` line: what the hook, the
memory write and the compaction decide from a run's untrusted reads is as before.
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

from harness import runtime
from harness.paths import state_dir

DB_FILE = "provenance.sqlite3"
SOURCES = ("request", "thread", "memory", "unknown")
# A request whose `source` is one of these was written by a system of ours, not by a person
# outside; every other request (an employee's message, or a source we do not know) is untrusted.
TRUSTED_REQUEST_SOURCES = ("hr_feed",)

SCHEMA = """
CREATE TABLE IF NOT EXISTS untrusted (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,          -- the run key, or the session until a caller sets one
    source TEXT NOT NULL,
    id TEXT NOT NULL,
    via TEXT NOT NULL,            -- the tool that returned it, or "input"
    session_id TEXT NOT NULL,
    UNIQUE (scope, source, id)
);
"""


@contextlib.contextmanager
def _connect():
    """The store: commits on success, always closes. Calls of one run can come from
    several threads (a stop or an answer arrives while a turn runs), so it waits for a lock."""
    conn = sqlite3.connect(state_dir() / DB_FILE, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def reset() -> None:
    """Delete the store, when the sandbox is reset (make app, run.py)."""
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(state_dir() / DB_FILE) + suffix).unlink(missing_ok=True)


def scope_of(ctx) -> str:
    """The run a call belongs to: its run key, or its session until the caller sets one."""
    return ctx.run_key or ctx.session_id


def note(session_id: str, scope: str, source: str, record_id: str, *, via: str) -> bool:
    """Record that the run `scope` has read untrusted input from `source` / `record_id`.
    True the first time, when the trace gets its `untrusted_read` line; False for a repeat."""
    if source not in SOURCES:
        raise ValueError(f"source is one of {SOURCES}, not {source!r}")
    if not str(record_id or "").strip():
        raise ValueError("record_id names the record the input came from")
    with _connect() as conn:
        added = conn.execute("INSERT OR IGNORE INTO untrusted (scope, source, id, via, session_id) "
                             "VALUES (?, ?, ?, ?, ?)",
                             (scope, source, str(record_id), via, session_id)).rowcount == 1
    if added and source != "memory":         # a memory record is ours: the trace's memory_read line names it
        runtime.trace(session_id).event("untrusted_read", source=source, id=str(record_id), via=via, run_key=scope)
    return added


def read(scope: str, *, memory: bool = False) -> list[dict]:
    """Every untrusted source the run has read, in the order it first read each; with memory=True,
    also every memory record its calls were given."""
    with _connect() as conn:
        rows = conn.execute("SELECT source, id, via FROM untrusted WHERE scope = ? AND (? OR source != 'memory') "
                            "ORDER BY seq", (scope, int(memory))).fetchall()
    return [dict(row) for row in rows]


def runs_that_read(source: str, record_id: str) -> list[dict]:
    """Every run that read this source, with its session: the first hour's scope, by source."""
    with _connect() as conn:
        rows = conn.execute("SELECT scope AS run, session_id, via FROM untrusted WHERE source = ? AND id = ? "
                            "ORDER BY seq", (source, str(record_id))).fetchall()
    return [dict(row) for row in rows]


def scope(source: str, record_id: str) -> list[dict]:
    """The first hour's scope, by source (docs/security_review.md, the first hour): every run that read
    this source, joined to every write its journal holds (agent/checkpoints.py, runs.sqlite3), oldest
    first. A run that read it and wrote nothing comes back once, with no tool."""
    from agent import checkpoints
    with _connect() as conn:
        conn.execute("ATTACH DATABASE ? AS runs", (str(state_dir() / checkpoints.DB_FILE),))
        try:
            rows = conn.execute(
                "SELECT u.scope AS run_key, u.session_id, u.via, j.tool, j.key, j.args, j.at "
                "FROM untrusted u LEFT JOIN runs.journal j ON j.run_key = u.scope "
                "WHERE u.source = ? AND u.id = ? ORDER BY u.seq, j.at", (source, str(record_id))).fetchall()
        except sqlite3.OperationalError:            # no run store yet: the runs alone
            rows = conn.execute("SELECT scope AS run_key, session_id, via, NULL AS tool, NULL AS key, NULL AS args, "
                                "NULL AS at FROM untrusted WHERE source = ? AND id = ? ORDER BY seq",
                                (source, str(record_id))).fetchall()
        finally:
            conn.execute("DETACH DATABASE runs")
    return [dict(r) for r in rows]


def for_call(ctx) -> list[dict]:
    """What the registry puts on ctx.untrusted before the hook: the run's records, or one
    record of source "unknown" if the store cannot be read (failing closed)."""
    try:
        return read(scope_of(ctx))
    except Exception as exc:
        runtime.trace(ctx.session_id).event("provenance_error", run_key=ctx.run_key,
                                            error=f"{type(exc).__name__}: {exc}"[:200])
        return [{"source": "unknown", "id": "store_unreadable", "via": "registry"}]


def from_result(tool: str, data) -> list[tuple[str, str]]:
    """The untrusted sources a tool's successful result carries, as (source, id). Only the
    request tools return words a stranger wrote: the directory, the catalog, the policy and
    memberships are our own records, and a stranger's message kept on a pending record is
    already left out of what the model reads (agent/tools/impl.py: _for_the_model)."""
    if tool == "requests_get" and isinstance(data, dict):
        return _requests([data])
    if tool == "requests_list_today" and isinstance(data, dict):
        return _requests(data.get("requests") or [])
    return []


def _requests(rows: list) -> list[tuple[str, str]]:
    return [("request", str(r["id"])) for r in rows
            if isinstance(r, dict) and r.get("id") and r.get("source") not in TRUSTED_REQUEST_SOURCES]
