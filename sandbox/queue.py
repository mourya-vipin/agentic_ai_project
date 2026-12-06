"""The work waiting, for the app's queue page: the alerts that fire now, what has arrived and each
item's status (open requests and open pending records), the runs held by an escalation, the runs
waiting for the operator or a stranger, and the stopped runs. The page itself adds the threads that
wait for an outside reply and the calls waiting for approval (app/main.py).
Owner: Shruti Tewaney (from Vipin Mourya).

Each item is {"id", "summary", "status", "since", ...}; the page shows any further key in its
"More" column. Alerts come first, then held runs: each one asks the operator to act.

An alert (agent/ops/alerts.py: current(), Aman Panigrahi's) is an item with "alert" (its name),
"signals" (its two signals), "first action" and "since" (when it fired). An open request that is
in progress but stalled, with no turn working on it and no run waiting on it, carries "stalled":
that is what a run the kill switch ended leaves behind, and the next "Please handle the new access
requests" takes only new ones, so the operator has to name it.
"""

from __future__ import annotations

import importlib
import re

from sandbox import db, pending, requests

SUMMARY = 90


def waiting() -> list[dict]:
    return alerts() + held() + runs() + arrived()


def alerts() -> list[dict]:
    """The composite alerts that fire now, each one item with its two signals and its first action. If
    they cannot be read, one item says so: an alert page that fails quietly would read as all clear."""
    module = _module("agent.ops.alerts")
    if module is None:
        return []
    try:
        fired = module.current()
    except Exception as exc:
        return [{"id": "ALERTS", "alert": "unread", "summary": f"the alerts could not be read: {type(exc).__name__}: "
                 f"{exc}"[:SUMMARY * 2], "status": "unread", "since": None}]
    return [{"id": a.id, "alert": a.name, "summary": a.meaning, "status": "fired", "since": a.fired_at,
             "signals": " and ".join(a.signals), "first action": a.first_action} for a in fired]


STALLED = ("in progress, but no run is working on it: name it to the agent, for example "
           "\"Please handle {id}\"")


def _being_worked_on() -> set[str]:
    """The requests a turn has claimed now, or a run waits on (a stranger, an approval, a stop)."""
    with db.connect() as conn:
        ids = {row["request_id"] for row in conn.execute("SELECT request_id FROM request_claims")}
    checkpoints = _module("agent.checkpoints")
    if checkpoints is not None:
        ids |= {str((cp.findings or {}).get("request_id")) for cp in checkpoints.waiting()
                if (cp.findings or {}).get("request_id")}
    return ids


def arrived() -> list[dict]:
    """The requests still open, and the pending records the operator has not closed."""
    open_now = requests.open_requests()
    worked_on = _being_worked_on() if any(r["status"] == "in_progress" for r in open_now) else set()
    items = [{"id": r["id"], "summary": " ".join(r["text"].split())[:SUMMARY], "status": r["status"],
              "since": r["received_at"], "thread": r["thread_id"]}
             | ({"stalled": STALLED.format(id=r["id"])} if r["status"] == "in_progress" and r["id"] not in worked_on
                else {})
             for r in open_now]
    items += [{"id": p["id"], "summary": _outside(p) if p["kind"] == "outside_message" else
               f"{p['kind'].replace('_', ' ')}"
               + (f" ({p['action']} {p['group_id']})" if p["group_id"] else "")
               + (f" for {p['employee_id']}" if p["employee_id"] else ""),
               "status": "waiting for the operator", "since": p["created_at"], "request": p["request_id"]}
              for p in pending.open_items()]
    return items


UNCHECKED_SENDER = " (the sender is as the message's address gives it, not checked)"


def _outside(p: dict) -> str:
    """A stranger's message that no run takes (agent/service.py: on_outside_reply; added by Aman Panigrahi).
    A person named on the line is the one the message's address gives: our code does not check it,
    and the line says so. A text cut to fit ends in "…"."""
    who = p["employee_id"] or "someone outside"
    said = " ".join(re.sub(r"^\s*SYNTHETIC\.\s*", "", p["body"] or "").split())     # the sandbox's mark, as the app drops it
    line = f"{who} wrote on {p['thread_id']} ({p['reason']}): {said}"
    if len(line) > SUMMARY * 2:
        line = line[:SUMMARY * 2 - 1] + "…"
    return line + (UNCHECKED_SENDER if p["employee_id"] else "")


def held() -> list[dict]:
    """Every run an escalation holds (Part 2, task 5), the ones past the day's cap marked."""
    escalation = _module("agent.escalation")
    if escalation is None:
        return []
    return [{"id": p["id"], "summary": f"{p['signal']}: {p['why']}"[:SUMMARY],
             "status": ("held, over the day's cap: open it with /packet " + p["id"]) if not p["sent"]
             else "held: waits for /answer " + p["id"],
             "since": p["created_at"], "run": p["run_key"], "needs": p["needs"], "ends held at": p["deadline"]}
            for p in escalation.held()]


def runs() -> list[dict]:
    """The runs that wait for the operator's approval or a stranger's reply, and the stopped ones."""
    checkpoints, control = _module("agent.checkpoints"), _module("agent.control")
    items = []
    if checkpoints is not None:
        for cp in checkpoints.waiting():
            wait = cp.waiting_for or {}
            kind = wait.get("kind")
            if kind == "escalation":
                continue                                    # listed by held()
            what = {"approval": f"waits for the operator's approval {wait.get('approval_id')}",
                    "reply": f"waits for a reply on {wait.get('thread_id')}",
                    "stop": "stopped"}.get(kind, f"waits ({kind})")
            items.append({"id": cp.run_key, "summary": f"{cp.use_case}: {' '.join(str(cp.task).split())}"[:SUMMARY],
                          "status": what, "since": cp.updated_at, "step": cp.current_step})
    if control is not None:
        listed = {i["id"] for i in items}
        for flag in control.flags(control.STOPPED):
            if flag["run_key"] not in listed:
                items.append({"id": flag["run_key"], "summary": "stopped by the operator",
                              "status": "stopped: /resume, /cancel or /rollback it", "since": flag["stopped_at"]})
    return items


def _module(name: str):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name != name:
            raise
        return None
