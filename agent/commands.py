"""The operator's commands, read by code before any model sees the message (Part 2, task 6).

Owner: Shruti Tewaney.

    /stop            stop every live run of this session
    /stop <n>        stop run n of this session
    /cancel <n>      end run n for good; what it did stays
    /resume <n>      lift run n's stop and carry on from its saved state
    /resume <n> <text>   the same, with the operator's new words for the run (an answer, a change)
    /rollback <n>    undo run n's writes, newest first, where they can be undone
    /rollback <n> list   show run n's writes, numbered, newest first, and undo nothing
    /rollback <n> 2 3    undo only those numbers of the list; the rest stay
    /answer <id> <text>   answer an escalation's packet (ESC-0001), from any console session
    /packet <id>     open an escalation's packet, one held over the day's cap included
    /kill <why>      switch the whole desk off: every tool call of every run is refused, not retried
    /kill            say whether the desk is switched off, by whom, why and since when
    /revive          switch the desk back on; a run the switch refused stays ended, and a run held
                     while it was off (a stranger's reply came) waits for /resume <run>

service.operator_turn calls handle() first. A message that is a command is
answered here and never queued, routed or shown to a model; any other message gets
None and goes on as usual. A command with a missing or malformed run number gets its
usage back, still without a model.
"""

from __future__ import annotations

import re

from agent import control
from harness import runtime
from harness.turns import Reply

COMMANDS = ("stop", "cancel", "resume", "rollback")
PACKET_COMMANDS = ("answer", "packet")
PACKET = re.compile(r"^\s*/(?P<name>answer|packet)\b\s*(?P<id>ESC-\d{1,6})?\s*(?P<text>.*)$", re.IGNORECASE | re.DOTALL)
NEEDS_RUN = ("cancel", "resume", "rollback")
COMMAND = re.compile(r"^\s*/(?P<name>[a-z]+)\b(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)
RUN_NO = re.compile(r"^\s*#?(?P<n>\d{1,6})\s*$")
RESUME_WITH = re.compile(r"^\s*/resume\s+#?(?P<n>\d{1,6})\s+(?P<text>\S.*)$", re.IGNORECASE | re.DOTALL)
KILL = re.compile(r"^\s*/kill\b\s*(?P<why>.*)$", re.IGNORECASE | re.DOTALL)
REVIVE = re.compile(r"^\s*/revive\b\s*(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)
ROLLBACK_PICK = re.compile(r"^\s*/rollback\s+#?(?P<n>\d{1,6})\s+(?P<pick>list|\d{1,4}(?:[\s,]+\d{1,4})*)\s*$",
                           re.IGNORECASE)

USAGE = {
    "stop": "/stop stops every run of this session; /stop <run number> stops one.",
    "cancel": "/cancel <run number> ends that run for good.",
    "resume": "/resume <run number> lifts that run's stop and carries on; words after the number go to the run.",
    "rollback": "/rollback <run number> undoes that run's writes, newest first; /rollback <run number> list "
                "numbers them, and /rollback <run number> 1 3 undoes only those.",
    "answer": "/answer <packet ID, such as ESC-0001> <your answer> answers a held run's question.",
    "packet": "/packet <packet ID, such as ESC-0001> shows what a held run needs.",
    "revive": "/revive switches the desk back on; it takes nothing after it.",
}


def parse(text: str) -> tuple[str, int | None, bool] | None:
    """(command, run number or None, well formed) for one of our commands, else None."""
    match = COMMAND.match(text or "")
    if not match or match["name"].lower() not in COMMANDS:
        return None
    name, rest = match["name"].lower(), match["rest"].strip()
    if not rest:
        return name, None, name not in NEEDS_RUN
    number = RUN_NO.match(rest)
    return (name, int(number["n"]), True) if number else (name, None, False)


def handle(session_id: str, text: str) -> Reply | None:
    """Answer a command, or return None so the message goes on to the inbox and the router."""
    packet = PACKET.match(text or "")
    if packet:
        return _packet_command(session_id, packet["name"].lower(), packet["id"], packet["text"].strip())
    kill = KILL.match(text or "")
    if kill:
        return _kill_switch(session_id, "kill", kill["why"].strip())
    revive = REVIVE.match(text or "")
    if revive:
        return _kill_switch(session_id, "revive", revive["rest"].strip())
    with_text = RESUME_WITH.match(text or "")
    if with_text:
        run_no, said = int(with_text["n"]), with_text["text"].strip()
        runtime.trace(session_id).event("operator_command", command="resume", run_no=run_no, well_formed=True,
                                        new_input=True)
        return control.resume(control.run_key(session_id, run_no), said)
    pick = ROLLBACK_PICK.match(text or "")
    if pick:
        run_no, which = int(pick["n"]), pick["pick"].lower()
        key = control.run_key(session_id, run_no)
        runtime.trace(session_id).event("operator_command", command="rollback", run_no=run_no, well_formed=True,
                                        pick=which)
        if which == "list":
            return control.rollback_list(key)
        return control.rollback(key, only=[int(x) for x in re.findall(r"\d+", which)])
    parsed = parse(text)
    if parsed is None:
        return None
    name, run_no, ok = parsed
    trace = runtime.trace(session_id)
    trace.event("operator_command", command=name, run_no=run_no, well_formed=ok)
    if not ok:
        return Reply(f"Nothing was done. {USAGE[name]}")
    if name == "stop":
        keys = control.stop(session_id, run_no)
        trace.end(control.END_STOPPED, ", ".join(keys))
        if not keys:
            return Reply(f"Run {run_no} was cancelled already; nothing to stop.")
        what = f"run {run_no}" if run_no is not None else "every run of this session"
        return Reply(f"Stopped {what}: no further tool call will run until you /resume, /cancel or /rollback it.",
                     actions=[f"stopped {k}" for k in keys])
    key = control.run_key(session_id, run_no)
    return {"cancel": control.cancel, "resume": control.resume, "rollback": control.rollback}[name](key)


def _kill_switch(session_id: str, name: str, words: str) -> Reply:
    """/kill <why>, /kill alone (the switch's state) and /revive: the whole desk's switch, from this
    console. Recorded as the operator of this session, with the switch's own log (agent/control.py)."""
    who = f"operator (console {session_id})"
    trace = runtime.trace(session_id)
    if name == "revive":
        trace.event("operator_command", command="revive", run_no=None, well_formed=not words)
        if words:
            return Reply(f"Nothing was done. {USAGE['revive']}")
        at = control.revive(who)
        if at is None:
            return Reply("The desk was not switched off; nothing changed.")
        trace.event("kill_switch", state="on", who=who, changed_at=at)
        return Reply("The desk is back on: new turns and replies run as usual. A run the switch refused stays "
                     "ended. A run held while it was off, because a stranger's reply came, waits for /resume "
                     "<run>, which carries it on with that reply. A message sent while it was off was not kept: "
                     "send it again. Nothing resumes on its own.", actions=[f"revived at {at}"])
    trace.event("operator_command", command="kill", run_no=None, well_formed=True, status_only=not words)
    if not words:
        return Reply(control.kill_words() + ("" if control.killed() else " To switch it off: /kill <why>."))
    if control.killed():
        return Reply("It was already switched off; the first pull stands. " + control.kill_words())
    at = control.kill(who, words)
    trace.event("kill_switch", state="off", who=who, why=words, changed_at=at)
    return Reply(control.kill_words() + " New messages are answered with this, and nothing is routed or run. A "
                 "run waiting for an approval ends killed if you approve it now. A stranger's reply that comes now "
                 "is kept on /pending and its run is held, for /resume after /revive. /revive, or make revive from "
                 "the shell, switches it back on.", actions=[f"killed at {at}"])


def _packet_command(session_id: str, name: str, packet_id: str | None, rest: str) -> Reply:
    from agent import escalation

    ok = bool(packet_id) and (name == "packet" or bool(rest))
    runtime.trace(session_id).event("operator_command", command=name, packet_id=packet_id, well_formed=ok)
    if not ok:
        return Reply(f"Nothing was done. {USAGE[name]}")
    if name == "packet":
        return escalation.open_packet(packet_id)
    return escalation.answer(packet_id, rest, session_id=session_id)
