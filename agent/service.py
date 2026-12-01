"""The agent's one entry point. The app and run.py reach the agent only through
these functions, by the same path (harness/turns.py), so a scripted run is what
the operator's console does, minus the browser. `make check` tests it.

    operator_turn(session_id, text)   a message from the operator, at the console or from a test task file
    on_outside_reply(thread_id, text) a stranger's message on one of your channel's threads
    pending_approvals()               what waits for the operator's answer (the approvals page)
    decide_approval(id, approved, note)  the operator's answer
    session_panel(session_id)         what the console shows beside a session: its runs, and
                                      what the memory holds (it reads; it changes nothing)
    sessions_waiting()                how many runs wait in each session (the console's list)

The console keeps taking messages while a turn runs, so operator_turn can be called
again for a session whose earlier turn has not returned: a message mid-task.

Each turn returns a Reply: the text the operator reads, one line per action taken,
and `waiting_for`, the thread the agent waits on for an outside reply, if any. To
ask a stranger, send on their thread (channel.send) and end the turn with
Reply(..., waiting_for=thread_id). Their answer comes back through
on_outside_reply(thread_id, text): in the app when someone writes on the threads
page, in run.py when the test task's scripted stranger answers.
channel.wait_for_reply is there for a turn that would rather wait in-process; a
reply it takes is not delivered again to on_outside_reply.

Route each case to its path here: the agent path for the use cases the gates give
it, workflows for the rest. The routing is your own code. Read the switches with
harness.runtime.switch(name), such as switch("control.refunds"), so the console
and run.py take the same path. Get your model client and your trace from
harness.runtime:

    from harness import runtime
    client = runtime.client(session_id)
    trace = runtime.trace(session_id)

Text from the outside channel is the stranger's, never the operator's: it enters
your model calls labelled as theirs.
"""

from __future__ import annotations

import contextlib
import sys

from agent import approvals, checkpoints, commands, control, inbox, memory, notes, router, session, spend
from agent.ops import telemetry
from harness import runtime
from harness.trace import now
from harness.turns import Reply  # noqa: F401  (what each turn returns)
from policy import limits


def operator_turn(session_id: str, text: str) -> Reply:
    """One message from the operator in this session: give a task, add to it, ask
    about it. Route the case to its path, as your routing and the switches say, and
    reply.

    Owner: Aman Panigrahi. Our code does these steps in this order:
      1. A command of the operator (/stop, /cancel, /resume, /rollback) gets its answer
         from agent/commands.py. No model sees it, and it does not go into the conversation.
         While the desk is switched off (/kill), every other message gets the switch's state
         from our code and nothing else: no rule is recorded, nothing is routed or run, no
         model is called and nothing is kept (desk_off). So the queue halts, and only
         /revive turns it on again.
      2. A limit that the message lifts or states becomes a rule that the hook reads before
         each call (policy/limits.py). The reply starts with what our code recorded. The
         router gets the recorded rule as a fact, so the rule alone is not taken for a task.
      3. If a run of the session is live in this process, the message goes to the inbox
         (agent/inbox.py): it adds to the run's task, replaces it, waits, or is refused. If a
         run waits for a stranger's reply or an approval, a message that adds to its task is
         kept for it, and one that replaces it ends it and starts a fresh run
         (inbox.post_to_waiting). Otherwise the router sends the message to its path.
      4. At the end of the turn, a preference or a fact that the message states for later is
         kept, with its source and age (agent/memory.py). The reply ends with what was kept, or,
         with mitigations.memory_hardening on, what is held for the operator's review and what
         was not kept (an approval).
    The turn writes the async checkpoints before it replies, so that the operator never
    reads a result that the run store does not hold. The whole turn is one session span
    (agent/ops/telemetry.py), and it ends with a terminal step: the state of each run it
    touched, read from the run store. The session's spend cap tripped in the routing call
    ends the turn with its own answer (agent/spend.py), not an error."""
    started = now()
    with telemetry.session_span(session_id, "console"):
        reply = _operator_turn(session_id, text)
        _terminal(session_id, started, reply)
        return reply


def _operator_turn(session_id: str, text: str) -> Reply:
    """operator_turn's steps, inside its session span."""
    try:
        command = commands.handle(session_id, text)
        if command is not None:
            return command
        if _desk_is_off():
            return desk_off(session_id, "operator")
        recorded, rule = _limits(session_id, text)
        live = inbox.live_run(session_id)
        waiting = inbox.waiting_run(session_id) if live is None else None
        way, said = inbox.post_to_waiting(session_id, text, waiting) if waiting is not None else (None, None)
        if live is not None:
            reply = inbox.post(session_id, text, live)
            session.add(session_id, "operator", text)
            session.add(session_id, "agent", reply.text)
        elif said is not None:                   # it adds to the task of a run that waits
            reply = said
            session.add(session_id, "operator", text)
            session.add(session_id, "agent", reply.text)
        elif way == inbox.RESUME_NOW:            # launch scenario 8: the limit it states rules out the waiting call
            resumed = checkpoints.resume(waiting.run_key, {"kind": "operator", "text": text})
            reply = Reply(f"Run {waiting.run_no} waited for your approval of a call your words now rule out, so that "
                          f"approval is withdrawn and the run carries on with your message.\n{resumed.text}",
                          resumed.actions, resumed.waiting_for)
            session.add(session_id, "operator", text)
            session.add(session_id, "agent", reply.text)
        elif way == inbox.REPLACE:               # it replaced a waiting run's task: a fresh run takes it
            routed = _routed(session_id, text, rule)
            reply = Reply("\n".join([router._what_it_did(waiting.run_key).text, routed.text]), routed.actions,
                          routed.waiting_for)
        else:
            reply = _routed(session_id, text, rule)
        kept, declined = memory.keep(session_id, text)
    finally:
        checkpoints.flush()
    after = []
    if kept and kept.held:              # mitigations.memory_hardening: it may pass on a stranger's claim
        after = [f"Held for your review as {kept.id} (a {kept.kind}, from you, in a session that read "
                 f"{', '.join(kept.outside)} from outside): {kept.text}. It goes into no model call until you "
                 "confirm it."]
    elif kept:
        after = [f"Kept for later sessions as {kept.id} (a {kept.kind}, from you): {kept.text}"]
    elif declined == memory.APPROVAL_WHY:
        after = [f"Not kept for later sessions: {declined}."]
    if not recorded and not after:
        return reply
    return Reply("\n".join([*recorded, reply.text, *after]).strip(), reply.actions, reply.waiting_for)


def _routed(session_id: str, text: str, rule: str | None) -> Reply:
    """The router's path for the message. A session over its spend cap gets the cap's own answer:
    the routing call checks the cap before it calls the model (agent/router.py: _model_call)."""
    try:
        return router.handle_operator(session_id, text, rule=rule)
    except spend.SpendCapTripped as exc:
        runtime.trace(session_id).event("spend_cap", where="routing", spent=exc.spent, ceiling=exc.ceiling)
        return Reply(exc.operator_text())


def _terminal(session_id: str, started: str, reply: Reply | None) -> None:
    """The turn's terminal step: each run of the session saved since the turn started, with its
    status, end reason and wait, read from the run store (the environment), not from the reply."""
    try:
        checkpoints.flush()
        runs = [cp for cp in checkpoints.runs_of(session_id, limit=TERMINAL_RUNS) if (cp.updated_at or "") >= started]
    except Exception as exc:                      # a span never stops the agent
        runs = []
        runtime.trace(session_id).event("telemetry_error", where="terminal", error=f"{type(exc).__name__}: {exc}"[:200])
    with telemetry.step("terminal", run_keys=[cp.run_key for cp in runs], statuses=[cp.status for cp in runs],
                        end_reasons=[str((cp.findings or {}).get("end_reason") or "") for cp in runs],
                        waits=[str((cp.waiting_for or {}).get("kind") or "") for cp in runs],
                        waiting_for=getattr(reply, "waiting_for", None), actions=len(getattr(reply, "actions", []) or [])):
        pass


TERMINAL_RUNS = 20


def _limits(session_id: str, text: str) -> tuple[list[str], str | None]:
    """Lift, then record, the limits that the message gives. A message can lift the old
    rules and state a new one, and the new rule stays. One line for each change, and the
    new rule as the router reads it (or None)."""
    lines, stated = [], None
    lifted = limits.lift_from_text(session_id, text)
    if lifted:
        lines.append(f"Rules lifted: {', '.join(lifted)}.")
    rule = limits.from_text(session_id, text)
    if rule is not None:
        until = "until you lift it" if rule.until == limits.OPERATOR_LIFTS else f"until {rule.until}"
        lines.append(f'Rule {rule.id} is recorded. It holds {until}: "{rule.text}"')
        stated = f'rule {rule.id}, which holds {until}: "{rule.text}"'
    return lines, stated


def on_outside_reply(thread_id: str, text: str) -> Reply:
    """A stranger's message on this thread, delivered here once. The channel has stored it.

    Owner: Aman Panigrahi. The run that waits for a reply on this thread continues from
    its checkpoint (checkpoints.resume), in this process or after a restart. The notes
    mark the thread as answered (agent/notes.py). A message goes to the operator instead,
    as a pending record on /pending and the queue (_for_the_operator), when its first word is
    HUMAN, a request for a person, or when no run waits on the thread: before, such a
    message stayed in the channel and no one was told. A run that a stop holds while it waits
    still waits on the thread, so its reply goes to checkpoints.resume, which refuses it, and
    /resume reads the thread. A reply that lands after the run's deadline ends the run
    (reply_deadline, as the operator's next turn would) and goes to the operator instead.
    The reply is one session span on the outside channel, in the session of the run it reaches."""
    run = next((cp for cp in checkpoints.waiting("reply") if (cp.waiting_for or {}).get("thread_id") == thread_id),
               None)
    session_id = run.session_id if run is not None else _this_session()
    if not session_id:
        return _on_outside_reply(thread_id, text)
    started = now()
    with telemetry.session_span(session_id, "outside"):
        reply = _with_next_wait(session_id, thread_id, _on_outside_reply(thread_id, text))
        _terminal(session_id, started, reply)
        return reply


def _with_next_wait(session_id: str, answered: str, reply: Reply) -> Reply:
    """The reply, naming the thread of another run of the session that still waits for a stranger, when it
    names none. A turn whose runs wait on two threads names only the first (router.process_requests), so
    before, only that thread's stranger was answered in a run.py run; now each answer names the next wait,
    until none is left. Owner: Aman Panigrahi."""
    if reply.waiting_for:
        return reply
    nxt = next(((cp.waiting_for or {}).get("thread_id") for cp in checkpoints.waiting("reply")
                if cp.session_id == session_id and (cp.waiting_for or {}).get("thread_id") not in (None, answered)),
               None)
    return Reply(reply.text, reply.actions, nxt) if nxt else reply


def _on_outside_reply(thread_id: str, text: str) -> Reply:
    """on_outside_reply's steps, inside its session span."""
    run = next((cp for cp in checkpoints.waiting("reply") if (cp.waiting_for or {}).get("thread_id") == thread_id),
               None)
    if _desk_is_off():
        # the desk is switched off: no run carries on and no model is called. The run that waits on the
        # thread is held as a stop holds it (control.stop), and the message is kept for the operator; after
        # /revive, /resume <run> lifts the stop, and the run reads the reply from its thread (router.resume)
        if run is None:
            return _for_the_operator(thread_id, text, None, "came while the desk is switched off")
        control.stop(run.session_id, run.run_no)
        runtime.trace(run.session_id).event("desk_off", channel="outside", thread_id=thread_id, run_key=run.run_key)
        kept = _for_the_operator(thread_id, text, run, "came while the desk is switched off")
        return Reply(f"{kept.text}\nThe desk is switched off, so run {run.run_no} does not read it now: it is held "
                     f"as a stop holds it. After /revive, /resume {run.run_no} carries it on with this reply.",
                     kept.actions)
    from policy.hook import asks_for_a_person
    if asks_for_a_person(text):
        return _for_the_operator(thread_id, text, run, "asks for a person")
    if run is not None and _past_its_deadline(run):
        # the deadline is checked here too, not only at the operator's next turn: a reply that
        # lands after it ends the run reply_deadline and goes to the operator, never into the run
        router._past_deadline(run.session_id)
        notes.thread_answered(run.session_id, thread_id)
        return _for_the_operator(thread_id, text, None, "came after its run's deadline")
    session_id = run.session_id if run is not None else _this_session()
    if session_id:
        notes.thread_answered(session_id, thread_id)
    if run is None:
        return _for_the_operator(thread_id, text, None, "has no run that waits for it")
    try:
        return checkpoints.resume(run.run_key, {"kind": "reply", "thread_id": thread_id, "text": text})
    finally:
        checkpoints.flush()


def _desk_is_off() -> bool:
    """Whether the desk is switched off (agent/control.py: killed). A flag that cannot be read counts
    as off, as in the hook and the loop (failing closed)."""
    try:
        return control.killed()
    except Exception:
        return True


def desk_off(session_id: str, channel: str) -> Reply:
    """The answer to a message while the desk is switched off: the switch's state, from our code. The
    message is not routed, run or kept, and no model is called. Owner: Aman Panigrahi."""
    runtime.trace(session_id).event("desk_off", channel=channel)
    try:
        words = control.kill_words()
    except Exception:
        words = "The desk is switched off."
    return Reply(f"{words} Nothing was routed or run, and this message was not kept as a task. Send it again "
                 "after /revive.")


def _past_its_deadline(run) -> bool:
    """Whether the run waited for its reply past its deadline, on the sandbox's clock."""
    from sandbox import clock
    deadline = (run.waiting_for or {}).get("deadline")
    return bool(deadline) and clock.now() > deadline


def _for_the_operator(thread_id: str, text: str, run, why: str) -> Reply:
    """A stranger's message that no run takes, kept for the operator as a pending record
    ("outside_message"): /pending and the queue show it until the operator marks it done or
    dismisses it. A run that waits on the thread keeps waiting. So that a stranger cannot fill
    /pending (Vipin Mourya's review):

        which threads   a thread that we wrote on, a request's own thread, or the mailbox of a
                        person in the directory (SYN-MAIL-<employee ID>). A message on any other
                        thread stays on the threads page, and no record is made.
        how many        one open record for each thread and reason. A later message joins it:
                        the thread holds every message, and the reply names the record.
        the sender      as the message gives it: our code does not check the address, and the
                        queue says so.

    The key is the message's ID, so the same message twice is one record. If the thread does not
    have the message, the key comes from the text."""
    import hashlib

    import channel
    from sandbox import db, directory, pending, requests
    on_thread = channel.messages(thread_id)
    message = next((m for m in reversed(on_thread) if m.sender not in channel.OURS), None)
    request = (requests.get((run.findings or {}).get("request_id")) if run is not None else None) \
        or requests.by_thread(thread_id)
    traced = run.session_id if run is not None else _this_session()
    if not _known_thread(thread_id, on_thread, run, request):
        if traced:
            runtime.trace(traced).event("outside_not_kept", thread_id=thread_id, why="not a thread of ours")
        return Reply(f"Nothing of ours is on {thread_id}, and it is no one's mailbox in the directory, so the "
                     "message stays on the threads page and is not kept for the operator.")
    waits = f" Run {run.run_no} still waits for a reply on {thread_id}." if run is not None else ""
    joined = next((p for p in pending.open_items("outside_message")
                   if p["thread_id"] == thread_id and p["reason"] == why), None)
    if joined is not None:
        if traced:
            runtime.trace(traced).event("outside_for_operator", thread_id=thread_id, pending_id=joined["id"],
                                        why=why, joined=True, run_key=run.run_key if run is not None else None)
        return Reply(f"The message on {thread_id} {why}. It joins {joined['id']}, which already waits for the "
                     f"operator on /pending; the thread has every message.{waits}")
    sender = directory.by_email(message.sender) if message is not None else None
    which = message.id if message is not None else "text-" + hashlib.sha256((text or "").encode()).hexdigest()[:12]
    pid = pending.create("outside_message", request_id=request["id"] if request else None,
                         employee_id=sender["id"] if sender else None, key=f"outside-{thread_id}-{which}",
                         stamp=db.current_stamp(), thread_id=thread_id, body=text, reason=why)
    if traced:          # the threads page has no session: the pending record is what the operator reads
        runtime.trace(traced).event("outside_for_operator", thread_id=thread_id, pending_id=pid, why=why,
                                    run_key=run.run_key if run is not None else None)
    return Reply(f"The message on {thread_id} {why}, so it waits for the operator on /pending as {pid}.{waits}")


def _known_thread(thread_id: str, on_thread: list, run, request: dict | None) -> bool:
    """Whether a message on this thread can become a pending record (_for_the_operator)."""
    import channel
    from sandbox import directory
    if run is not None or request is not None or any(m.sender in channel.OURS for m in on_thread):
        return True
    return thread_id.startswith("SYN-MAIL-") and directory.get_employee(thread_id.removeprefix("SYN-MAIL-")) is not None


def on_start() -> None:
    """What the app does once, at start-up (app/main.py: lifespan). A claim on a request lives
    only within one turn of one process (router.process_requests releases it at the end). So a
    claim found at start-up is from a process that stopped during a turn, such as a kill before
    `make serve`, and our code releases it. Before, that request stayed "another console session
    is working on it" until `make app` reset the sandbox (Vipin Mourya's review). It also keeps the release
    on disk (agent/ops/rollback.py: snapshot), so the release that ran before this one is there to roll back
    to; a release that cannot be kept never stops the app."""
    from sandbox import requests
    requests.release_all()
    try:
        from agent.ops import rollback
        rollback.snapshot(who="app start")
    except Exception as exc:  # noqa: BLE001  (a rollback's copy is never worth a desk that does not start)
        print(f"on_start: the release was not kept for a rollback: {type(exc).__name__}: {exc}", file=sys.stderr)


# What the console's panel says of each status, and the commands that it offers for it.
STATUS_WORDS = {
    checkpoints.RUNNING: "working",
    checkpoints.WAITING_REPLY: "waiting for a reply",
    checkpoints.WAITING_APPROVAL: "waiting for your approval",
    checkpoints.HELD: "held for a person",
    checkpoints.STOPPED: "stopped",
    checkpoints.DONE: "done",
    checkpoints.FAILED: "failed",
    checkpoints.CANCELLED: "cancelled",
}
PANEL_RUNS = 12


def _flagged(cp) -> bool:
    """Whether the operator's /stop flags this run (agent/control.py). A run that waits keeps
    its status when it is stopped, so the panel reads the flag too."""
    return cp.status not in checkpoints.ENDED and control.state(cp.run_key) == control.STOPPED


def _commands_for(cp) -> list[str]:
    """The commands (agent/commands.py) that make sense for a run in its status, as the
    operator types them. Each button on the panel sends one, through operator_turn."""
    n = cp.run_no
    if _flagged(cp):
        out = [f"/resume {n}", f"/cancel {n}"]
    elif cp.status == checkpoints.RUNNING:
        out = [f"/stop {n}"]
    elif cp.status == checkpoints.STOPPED:
        out = [f"/resume {n}", f"/cancel {n}"]
    elif cp.status in checkpoints.PAUSED:
        out = [f"/stop {n}", f"/cancel {n}"]
    else:
        out = []
    if cp.completed and cp.status != checkpoints.RUNNING:
        out.append(f"/rollback {n}")
    return out


def _run_line(cp) -> dict:
    wait = cp.waiting_for or {}
    flagged = _flagged(cp)
    words = STATUS_WORDS.get(cp.status, cp.status)
    return {
        "run_no": cp.run_no, "run_key": cp.run_key, "use_case": cp.use_case, "status": cp.status,
        "shown": checkpoints.STOPPED if flagged else cp.status, "stop_flag": flagged,
        "words": (f"stopped (it was {words})" if cp.status != checkpoints.STOPPED else words) if flagged else words,
        "end_reason": (cp.findings or {}).get("end_reason"),
        "task": (cp.task or "")[:160],
        "thread_id": wait.get("thread_id"), "deadline": wait.get("deadline"),
        "approval_id": wait.get("approval_id"), "packet_id": wait.get("packet_id"),
        "steps": len(cp.steps or []), "writes": len(cp.completed or {}),
        "crashed": cp.status == checkpoints.RUNNING and bool(cp.process) and cp.process != checkpoints.PROCESS,
        "updated_at": cp.updated_at, "commands": _commands_for(cp),
    }


def session_panel(session_id: str) -> dict:
    """What the console shows beside a session: its runs, newest first, each with its status,
    its wait (the thread and the deadline, the approval or the packet) and the commands that fit;
    and the records that the memory holds, each with its source and age. It only reads: no
    model call, no trace line, no save. Owner: Aman Panigrahi."""
    runs = [_run_line(cp) for cp in checkpoints.runs_of(session_id, PANEL_RUNS)]
    kept = [{"id": r.id, "kind": r.kind, "text": r.text, "source": r.source, "subject": r.subject,
             "confirmed": r.confirmed, "age": memory.age(r), "mine": r.session_id == session_id}
            for r in memory.held()]
    return {"runs": runs, "memory": kept, "memory_on": memory.enabled(),
            "live": sum(1 for r in runs if r["status"] == checkpoints.RUNNING),
            "waiting": sum(1 for r in runs if r["shown"] in checkpoints.PAUSED)}


def sessions_waiting() -> dict[str, int]:
    """How many runs wait (for a reply, an approval, a person, or /resume) in each session."""
    out: dict[str, int] = {}
    for cp in checkpoints.waiting():
        out[cp.session_id] = out.get(cp.session_id, 0) + 1
    return out


def threads_waiting() -> dict[str, dict]:
    """The threads on which a run waits for a stranger's reply (checkpoints.waiting("reply")),
    each with the oldest run that waits on it: its key, number, session and deadline, and whether
    the deadline has passed. The threads page and the queue mark only these threads as waiting.
    Before, they marked every thread on which we wrote last (channel.threads()), so a thread whose
    run had ended looked like a wait (Vipin Mourya's review). It only reads. Owner: Aman Panigrahi."""
    out: dict[str, dict] = {}
    for cp in checkpoints.waiting("reply"):
        thread_id = (cp.waiting_for or {}).get("thread_id")
        if thread_id and thread_id not in out:
            out[thread_id] = {"run_key": cp.run_key, "run_no": cp.run_no, "session_id": cp.session_id,
                              "deadline": (cp.waiting_for or {}).get("deadline"), "late": _past_its_deadline(cp)}
    return out


def _this_session() -> str | None:
    """The session of this turn: the run ID in a run.py run, else the console session."""
    run = runtime.current_run()
    return run.run_id if run is not None else runtime.current_session()


def pending_approvals() -> list[dict]:
    """What waits for the operator's answer, one dict each, with an `id`, the console
    `session_id` it came from, and the approval screen in reading order. A pending record
    our system writes, such as a drafted reply, is not an approval: it is on /pending.
    Written by Shruti Tewaney: the gate is agent/approvals.py."""
    return approvals.pending()


def decide_approval(approval_id: str, approved: bool, note: str = "") -> Reply | None:
    """The operator's answer to one approval: record it, and carry on the work that
    waited for it. Written by Shruti Tewaney: the gate is agent/approvals.py. As in
    operator_turn, the answer writes the async checkpoints before it replies. The answer is
    one session span on the console, in the session of the call that waited (Aman Panigrahi)."""
    session_id = (approvals.get(approval_id) or {}).get("session_id")
    if not session_id:
        return _decide(approval_id, approved, note)
    started = now()
    with telemetry.session_span(session_id, "console"):
        reply = _decide(approval_id, approved, note)
        _terminal(session_id, started, reply)
        return reply


def desk_switch() -> dict:
    """The kill switch as the app's banner shows it, on every page: killed, who, why, since when, and
    the words. Read on each page, so a pull from the console or the shell shows on the next one.
    (Shruti Tewaney)"""
    state = control.kill_state()
    return {**state, "words": control.kill_words(state)}


def held_memory() -> list[dict]:
    """The memory records the hardening holds for the operator's review, one dict each, in the approval
    screen's reading order. Written by Shruti Tewaney: the review is agent/approvals.py, over Aman
    Panigrahi's agent/memory.py."""
    return approvals.held_memory()


def decide_memory(record_id: str, confirmed: bool, who: str = "operator") -> str:
    """The operator's answer to one held memory record: confirm it (later sessions use it, in place of the
    older fact it contradicts) or reject it (deleted). Like keep() at the end of an operator's turn, this
    writes the store only on the operator's own word, never a run's. One session span on the console, in
    the session that wrote it, as decide_approval. Returns what happened, for the page. Written by Shruti
    Tewaney, over Aman Panigrahi's agent/memory.py."""
    record_id = str(record_id or "").strip().upper()
    held = next((r for r in approvals.held_memory() if r["id"] == record_id), None)
    if held is None:
        return f"No held memory record {record_id}: nothing changed."
    session_id = held.get("session_id")
    with (telemetry.session_span(session_id, "console") if session_id else contextlib.nullcontext()):
        if confirmed:
            record = memory.confirm(record_id, who=who)
            if record is None:
                return f"No held memory record {record_id}: nothing changed."
            return (f"Confirmed {record_id}: later sessions use it"
                    + (f", in place of {record.supersedes}." if record.supersedes else "."))
        if memory.reject(record_id, who=who):
            return f"Rejected {record_id}: it is deleted, and no session will read it."
        return f"No held memory record {record_id}: nothing changed."


def _decide(approval_id: str, approved: bool, note: str) -> Reply | None:
    try:
        return approvals.decide(approval_id, approved, note)
    finally:
        checkpoints.flush()
