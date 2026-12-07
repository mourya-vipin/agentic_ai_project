"""The bounded agent loop: the model picks each step and when to stop; our bound
ends the run from outside (Lecture 1, slide 20).

Owner: Aman Panigrahi. Used by U4 (nonstandard_request), U5 (operator_review),
and U6 (bulk_change) when plan.bulk_change is off.

Reused from Aman's Assignment 1 (amanpanigrahi2305/agentic-ai-assignment1,
agent/loop.py): the bound checked in code before every model call, each assistant
turn appended unchanged, and all of a step's tool results sent back in one user
turn. Changed to fit: every tool call goes through our registry (which validates,
keys and traces it), the bound and end reasons are ours (agent/bounds.py), the token
budget counts this loop's own tokens, and the repeat check, the protocol-error stop
and the progress lines are new.

Before every model call, in this order: the step limit, the token budget (tokens
since this loop started, from the metered client), the wall clock. Each tool call of
the model's gets only what is left of the wall clock (CallContext.deadline; the
registry caps the MCP call's timeout at it), so a hung call cannot run the turn past
its bound, and the next check ends it. Each model call gets the same: what is left of
the wall clock is its request timeout, and it is not sent again (model_call; the
model-change arms: one model call hung for 600 s, the vendor client's default, and a
120 s turn ran for 614 s). A model call that times out ends the turn with wall_clock. The first one reached ends the loop with its own reason; the model's retries after an error count
as steps like any other. The loop ends early when a tool result carries an end
reason (critique_held), or on the second protocol error in the loop.

Milestone 2. The caller opens the run (agent/checkpoints.py) and gives its key. Before
each model call, the loop also does these two steps:
  - It reads the stop flag (agent/control.py). A stopped run ends with "stopped" and
    makes no more model calls. When the hook refuses a tool call because the run is
    stopped, the loop ends with "stopped" at once, and the step makes no more calls.
  - It builds the call with context.assemble. A call that cannot fit ends the
    loop with budget_unfit. After a compaction, the loop keeps the compacted messages,
    so that the compaction holds. It does not keep the notes or the memory, because
    assemble adds them again to each call.
Each tool call carries the run key and origin "agent". The text of a send passes
disclosure.stamp_call before the registry.

Before the calls of a step run, the loop saves them with their arguments (a write-ahead
record), and after the step it saves the run again (checkpoints.save_step): the messages,
and a record of each call with its arguments, its key and its end reason. A write that
fails with a transient or protocol error takes the three exits (agent/exits.py). carry_on() continues
a saved run from there, after an approval, a reply, /resume or the operator's words
(router.resume calls it). A new run and a resumed run use the same loop (_drive).

Before each model call, the loop also reads the operator's messages mid-task (inbox.take):
one that adds to the task goes in at the end of the conversation, and one that replaces it
ends the loop with "replaced".

A run that asks a stranger (channel_ask_template) carries on with its turn. When the model
ends the turn, the run is saved as waiting for the reply, with the thread and a deadline
(bounds.reply_deadline), and the LoopResult names the thread (waiting_for).

The system prompt of each call ends with today's date on the desk's clock (sandbox/clock.py),
so the model never guesses the date.

A U4 run must write its reply to the requester with a tool. The requester never reads the
model's answer, which goes to the operator. When the model ends a U4 turn and the run's journal
holds no reply_draft and no reply_send, our code tells it so, once, and the loop goes on
(NO_REPLY; a reply_missing line in the trace). A turn that waits for a stranger is not checked.

Who a U4 run asks first, and what it proposes, is decided by our code as well as the prompt (u4_route,
from Shruti Tewaney's smoke run from X'): a request that names a system with no level word, so it leaves out
read or edit, asks the requester before any grant, proposal or manager question about that system's groups
(ask_the_requester_first; l03a, l03b); the requester's own group that needs the manager asks the manager, and is
not proposed in its place (ask_the_manager_first; l19, l21); a manager question or draft for "the same access
as" a colleague is proposed instead (t04), and a manager confirmation draft for the requester's own group goes
on the channel as a question, unless an operator preference is in memory (manager_route; l19, t09). Each
refused call gets a note that says what to do, and a line in the trace. A U4 turn that ends with its request
still new, in the turn that opens the run, is told so, once (NO_STATUS; a status_missing line; l12a).
From the smoke run at 9559a6a: a question to the requester drafted before the run has done anything goes with
reply_send when the detail is missing, and to the manager when the request already names a group that needs them
(question_route; l03b, l21); "done" is refused for a request every write of which failed in the turn (not_done;
l12b); and a reply_send the target kept as an earlier, different message is not a reply, so the turn is told to
draft it (REPEATED_SEND; a send_repeated line; l03a).

When a run's last answer says that a message went out ("informed", "sent", "told") and the
run's journal holds no send, our code adds a line that says no message went out, with what the
run drafted (_not_sent; a send_not_made line in the trace). U5 is not checked: it only reads.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date

from agent import bounds, checkpoints, context, control, disclosure, exits, inbox, provenance, spend
from agent.bounds import Bound
from agent.ops import telemetry
from agent.detectors import RepeatTracker
from agent.registry import AWAITING_APPROVAL, CallContext, get_registry
from harness import runtime
from harness.client import tool_result
from policy.hook import KILLED_TEXT
from sandbox import clock

PROGRESS_EVERY = 3        # steps between the progress lines the console shows (Lecture 1, slide 34)
MAX_PROTOCOL_ERRORS = 2   # the second protocol error in one loop ends it
NOT_RUN = "Not run: the operator stopped this run before this call."
DEFERRED = "deferred"     # a call after one that waits for an approval, in the same step
DEFERRED_TEXT = ("Not run yet: an earlier call of this step waits for the operator's approval. Our code makes "
                 "this call, with these arguments, once the operator approves; do not make it again.")
STOP_LIFTED = ("[from our code] The operator lifted the stop on this run. A call that the stop "
               "refused did not run: make it again if it is still needed.")
RESTARTED = ("[from our code] The process stopped during this run (a crash, or a restart of the app). The run "
             "carries on from its last saved step. Each write that it made is done once: do not make it again.")
CLOSED_ELSEWHERE = ("[from our code] While this run waited, someone else closed {request}: its status is now "
                    "{status}{note}. Act on the record as it is now: make no write under {request}, and tell the "
                    "operator what changed.")
ASK_THE_MANAGER = ("[from our code] Not run: the policy says {group} needs {requester}'s manager, whom no one has "
                   "asked yet, and {request}'s text names it, so a proposal would leave the operator to decide what "
                   "only the manager knows. If the request does not say which of the system's groups {requester} "
                   "needs (read or edit), ask {requester} first, as your instructions say, and no one else yet. If "
                   "{requester} asks for {group}, ask the manager first with "
                   "channel_ask_template (template manager_confirm, employee_id {requester}, group_id {group}, "
                   "request_id {request}); our code finds the manager in the directory ({manager}). Then draft the "
                   "reply, set the request to pending_operator, and end your turn. If {requester} does not ask for "
                   "it (the text names it only to turn it down, for example), leave it out: do not propose it, and "
                   "carry on with the rest of the request.")
CLOSED = ("done", "refused")                  # a request that is closed: no run's write rests on it any more
STATUS_TOOLS = ("requests_set_status", "update_request")    # the tool, and its Milestone 1 alias
JOB_TOOLS = ("access_grant", "access_revoke", "access_propose_change")   # a change of access, made or proposed
REPLY_REQUIRED = ("nonstandard_request",)     # the use cases whose run must write a reply to the requester
REPLY_TOOLS = ("reply_draft", "reply_send")
NO_STATUS = ("[from our code] This run has not set the status of {request} in this turn. Set it now with "
             "requests_set_status: done if everything asked for is done, pending_operator if anything waits for a "
             "person, refused if nothing can be done. Then finish.")
ASK_THE_REQUESTER = ("[from our code] Not run: {request}'s text names {system} but not which of its groups (read or "
                     "edit) {requester} needs, and no one has asked {requester} yet. Grant, propose and ask a manager "
                     "nothing yet. Ask {requester} one short question that ends in a question mark, with reply_send "
                     "(recipient_employee_id {requester}, request_id {request}); the operator approves it first. Then "
                     "end your turn: the answer comes later, marked as theirs.")
PROPOSE_SAME_ACCESS = ("[from our code] Not run: {request} asks for the same access as a colleague, so {requester} did "
                       "not name {group}, and no manager is asked about it. Write it down for the operator with "
                       "access_propose_change (action grant, employee_id {requester}, group_id {group}, request_id "
                       "{request}, and the reason), then carry on with the rest of the request.")
ASK_ON_THE_CHANNEL = ("[from our code] Not run: a manager confirmation draft waits for the operator, so no question "
                      "reaches {manager} and the run cannot wait for the answer. Ask with channel_ask_template "
                      "(template manager_confirm, employee_id {requester}, group_id {group}, request_id {request}); "
                      "our code finds the manager in the directory. A draft in its place is only for when the "
                      "operator's preference in memory asks for one.")
DETAIL_TOOLS = ("access_grant", "access_propose_change", "channel_ask_template", "manager_confirmation_draft")
ASK_WITH_SEND = ("[from our code] Not run: a draft waits for the operator to send it, so your question would not reach "
                 "{requester} and the run could not wait for the answer. {request}'s text leaves out which group (read "
                 "or edit) {requester} needs: ask with reply_send (recipient_employee_id {requester}, request_id "
                 "{request}), one short question that ends in a question mark; the operator approves it first. Then "
                 "end your turn.")
ASK_NOT_THE_REQUESTER = ("[from our code] Not run: {request}'s text already names {group}, which needs {requester}'s "
                         "manager, so there is nothing to ask {requester}. Ask the manager with channel_ask_template "
                         "(template manager_confirm, employee_id {requester}, group_id {group}, request_id {request}); "
                         "our code finds the manager in the directory ({manager}). Then draft the reply, set the request "
                         "to pending_operator, and end your turn.")
NOT_THEIRS = ("[from our code] Not run: {request} asks to take access away from {person}, and {requester} is neither "
              "{person} nor {person}'s manager. Only the person or their manager may ask for a change to their "
              "access, so there is nothing to ask a manager, propose or remove, and nothing goes to anyone else. "
              "Draft one reply to {requester} with reply_draft (recipient_employee_id {requester}, request_id "
              "{request}) that says so, set the request to refused, and end your turn.")
NOT_DONE = ("[from our code] Not run: every write this run made for {request} failed ({failed}), and none landed, so "
            "{request} is not done. Set it to pending_operator with a note that says what did not happen, and tell "
            "the requester that it is not done yet.")
REPEATED_SEND = ("[from our code] Your reply_send was not sent: {thread} already holds this run's one message under "
                 "{request} (message {message}), so the target kept that one. The requester has not had your reply. "
                 "Draft it now with reply_draft (recipient_employee_id {recipient}, request_id {request}) for the "
                 "operator, and then finish.")
MANAGER_TOOLS = ("channel_ask_template", "manager_confirmation_draft")
NO_REPLY = ("[from our code] This run has written no reply to the requester for {request}. The requester does "
            "not read your answer: it goes to the operator. Write the reply now with the tool that your instructions "
            "give (reply_draft, or reply_send after a manager's answer), with request_id {request}, and then finish.")


@dataclass
class LoopResult:
    text: str                                         # what the operator reads
    actions: list[str] = field(default_factory=list)  # one line per effect
    end_reason: str = ""                              # one of the names in agent/bounds.py
    steps: int = 0
    waiting_for: str | None = None                    # the thread of a stranger the run waits for


def run_loop(session_id: str, *, use_case: str, system: str, user_content: str,
             tools: list[str], bound: Bound, request_id: str | None = None,
             run_key: str | None = None, memory: list | None = None) -> LoopResult:
    """A new run of the loop, from its task. `memory` is what memory.for_call chose for the run:
    each call of the run carries it, at the end of the call (context.assemble)."""
    return _drive(session_id, use_case=use_case, system=system, tools=tools, bound=bound, request_id=request_id,
                  run_key=run_key, messages=[{"role": "user", "content": user_content}], step=0, actions=[],
                  memory=memory)


def carry_on(cp, event: dict, *, system: str, tools: list[str], bound: Bound,
             memory: list | None = None) -> LoopResult:
    """Continue a saved run of the loop after one event (router.resume). The run goes on
    from its saved messages, or from its task when no step was saved (the exit mode, or a
    crash before the first step). What the event adds:

        approval     each call that waited for the operator's approval is made again with
                     the same arguments. The gate lets that exact call through once, and its
                     result takes the place of the "waiting" result. A denial does not come here.
        reply        the stranger's reply, labelled as theirs (context.label)
        stop_lifted  a line from our code: the stop is lifted, and a call that the stop
                     refused did not run. Then the operator's new words, if any. Each call
                     that waited for the approval the stop withdrew is made again, so the
                     gate asks again and the run waits on the new approval
        operator     the operator's words (the answer to an escalation)
        restart      the process stopped during the run. The step that was running when it
                     stopped is finished first: each write takes the three exits
                     (agent/exits.py), and each read is made again. A call that waited for an
                     approval takes the three exits too, with a read of the target first, as
                     our code can stop while it makes the approved call. Then a line from our code

    The bound is new: a resumed turn is a turn of its own."""
    findings = cp.findings or {}
    messages = [dict(m) for m in (cp.messages or [{"role": "user", "content": cp.task}])]
    step, actions = cp.current_step or 0, []
    # launch scenario 19: our code reads the run's request again when the run resumes. If someone else closed
    # it while the run waited, an approved change of access is not made (no write rests on the old value; a
    # reply still goes), and the model reads what changed, once
    closed = closed_elsewhere(cp, messages) if event.get("kind") != "restart" else None
    asked = None
    if closed is not None and event.get("kind") == "approval" and _waits_on_a_change(cp):
        messages = _say_once(messages, closed)
    elif event.get("kind") == "approval":
        ended = _make_approved_calls(cp, messages, step, actions)
        if ended is not None:
            runtime.trace(cp.session_id).end(ended, f"step {step}: an approved call ended the turn again")
            return LoopResult(_ended_text(ended, "", messages), actions, ended, step)
        if closed is not None:
            messages = _say_once(messages, closed)
        asked = asked_the_requester(cp)
    elif event.get("kind") == "restart":
        messages, ended, held = _finish_the_step(cp, messages, actions)
        if ended is not None:
            runtime.trace(cp.session_id).end(ended, f"step {step}: the step that the stop of the process cut")
            return LoopResult(held or _ended_text(ended, "", messages), actions, ended, step)
        messages = _with_text(messages, RESTARTED)
    else:
        if event.get("kind") == "reply":
            _note_reply(cp, event)
        messages = _with_text(messages, _event_text(event))
        if closed is not None:
            messages = _say_once(messages, closed)
        if event.get("kind") == "stop_lifted":
            # the brief's Resume: "ask again any approval the stop withdrew". The stop withdrew the
            # approval each waiting call had, so making the call again asks again, and the run waits
            # on the new approval; the operator's words, if any, are in the conversation already
            ended = _make_approved_calls(cp, messages, step, actions)
            if ended is not None:
                runtime.trace(cp.session_id).end(ended, f"step {step}: the stop's withdrawn approval, asked again")
                return LoopResult(_ended_text(ended, "", messages), actions, ended, step)
    return _drive(cp.session_id, use_case=cp.use_case, system=system, tools=tools, bound=bound,
                  request_id=findings.get("request_id"), run_key=cp.run_key, messages=messages, step=step,
                  actions=actions, cp=cp, memory=memory, asked=asked)


def _drive(session_id: str, *, use_case: str, system: str, tools: list[str], bound: Bound,
           request_id: str | None, run_key: str | None, messages: list[dict], step: int, actions: list[str],
           cp=None, memory: list | None = None, asked: str | None = None) -> LoopResult:
    """The loop itself, for a new run and for a resumed one. After each step it saves the
    run (checkpoints.save_step): the record of each call and the messages."""
    client = runtime.client(session_id)
    trace = runtime.trace(session_id)
    registry = get_registry()
    repeats = RepeatTracker()
    done = bounds.ANSWERED if use_case == "operator_review" else bounds.DONE
    trace.event("bound", use_case=use_case, request_id=request_id, max_steps=bound.max_steps,
                token_budget=bound.token_budget, wall_clock_s=bound.wall_clock_s, from_step=step)
    if cp is None and run_key is not None:
        cp = checkpoints.load(run_key)          # the router saved the run when it opened it
    task = messages[0]["content"] if isinstance(messages[0].get("content"), str) else None
    system = dated(system)
    first, start, start_tokens = step, time.monotonic(), client.total_tokens
    # the turn's wall clock, as a time.time() value: each tool call gets only what is left of it (the registry
    # caps the MCP call's timeout at it), so one hung call cannot run the turn past its bound (game day round 2,
    # finding 6: a 120 s run ran for 249 s)
    deadline = time.time() + bound.wall_clock_s
    text, calls_made, protocol_errors = "", 0, 0
    # the thread of a question this turn sent (to a manager, or, approved just before, to the requester)
    told_no_reply = False                           # NO_REPLY is sent at most once a turn
    told_no_status, status_set = False, False       # NO_STATUS, at most once a turn; a status set in this turn
    landed, failed = set(), {}                       # this turn's writes per request: landed, and failed (by tool)
    repeated, replied, told_repeat = None, False, False   # a reply_send the target kept as an earlier message

    def end(reason: str, detail: str, said: str) -> LoopResult:
        trace.end(reason, detail)
        return LoopResult(said, actions, reason, step)

    while True:
        used, elapsed = client.total_tokens - start_tokens, time.monotonic() - start
        if step - first >= bound.max_steps:
            return end(bounds.STEP_LIMIT, f"{bound.max_steps} model calls", _stopped("the step limit", text, actions))
        if used >= bound.token_budget:
            return end(bounds.LOOP_TOKEN_BUDGET, f"{used:,} >= {bound.token_budget:,} tokens before step {step + 1}",
                       _stopped("the token budget", text, actions))
        if elapsed >= bound.wall_clock_s:
            return end(bounds.WALL_CLOCK, f"{elapsed:.1f}s >= {bound.wall_clock_s:g}s before step {step + 1}",
                       _stopped("the time limit", text, actions))
        if _desk_off():                            # the kill switch, before the stop, as the hook asks them
            return end(control.END_KILLED, f"the desk is switched off; before step {step + 1}",
                       f"Stopped before step {step + 1}: {KILLED_TEXT}" + (f" Last said: {text}" if text else ""))
        if control.stopped(run_key):
            return end(control.END_STOPPED, f"{run_key} stopped by the operator before step {step + 1}",
                       f"Stopped by the operator before step {step + 1}." + (f" Last said: {text}" if text else ""))
        for said in inbox.take(run_key):          # the operator's messages mid-task (agent/inbox.py)
            if said["way"] == inbox.REPLACE:
                return end(bounds.REPLACED, f"before step {step + 1}: the operator's message replaced the task",
                           f"Stopped before step {step + 1}: your new message replaced this task.")
            messages = _with_text(messages, f"[from the operator, mid-task, adding to the task] {said['text']}")
            trace.event("midtask_taken", run_key=run_key, way=said["way"], step=step + 1)
        built = context.assemble("loop", system=system, session_id=session_id, run_key=run_key, task=task,
                                 history=messages, tool_names=tools, registry=registry, use_case=use_case,
                                 memory=memory)
        if built.unfit:
            return end(context.BUDGET_UNFIT, f"{built.tokens:,} > {context.budget():,} tokens before step {step + 1}",
                       _stopped("the context budget", text, actions))
        messages = _kept(built, messages)
        try:
            spend.ensure(session_id)               # the session's cap, before the call (agent/spend.py)
        except spend.SpendCapTripped as exc:
            return end(spend.END_REASON, f"${exc.spent:.2f} >= ${exc.ceiling:.2f} before step {step + 1}",
                       exc.operator_text() + (f" Last said: {text}" if text else ""))

        step += 1
        try:
            response = model_call(client, built, session_id=session_id, purpose=use_case, run_key=run_key,
                                  deadline=deadline)
        except ModelTimeout as exc:
            trace.event("model_timeout", run_key=run_key, request_id=request_id, step=step,
                        timeout_s=round(exc.timeout_s, 1))
            return end(bounds.WALL_CLOCK, f"the model call of step {step} had {exc.timeout_s:.1f}s left of "
                                          f"{bound.wall_clock_s:g}s and did not answer in it",
                       _stopped("the time limit", text, actions))
        trace.model_call(step, response, purpose=use_case, request_id=request_id, run_key=run_key,
                         content=response.content)
        text = response.text or text
        calls = response.tool_calls
        if not calls and asked is not None:
            # the model asked a stranger and finished its turn: the run waits for the reply
            messages.append(response.assistant_message())
            wait = {"kind": "reply", "thread_id": asked, "deadline": bounds.reply_deadline()}
            if cp is not None:
                cp.messages = [dict(m) for m in messages]
                cp.status, cp.waiting_for = checkpoints.WAITING_REPLY, wait
                checkpoints.save(cp, mode="sync")
            trace.end(bounds.WAITING_REPLY, f"asked on {asked}; the deadline is {wait['deadline']}")
            return LoopResult(response.text, actions, bounds.WAITING_REPLY, step, waiting_for=asked)
        if not calls and repeated is not None and not replied and not told_repeat:
            # l03a: after the answer, a reply_send that the target kept as the earlier question; no reply went out
            told_repeat = True
            messages.append(response.assistant_message())
            messages = _with_text(messages, REPEATED_SEND.format(**repeated))
            trace.event("send_repeated", run_key=run_key, request_id=request_id, step=step,
                        message_id=repeated["message"])
            continue
        if not calls and not told_no_reply and _reply_missing(use_case, run_key, request_id):
            # a U4 turn that ends with no reply to the requester: our code says so, once
            told_no_reply = True
            messages.append(response.assistant_message())
            messages = _with_text(messages, NO_REPLY.format(request=request_id))
            trace.event("reply_missing", run_key=run_key, request_id=request_id, step=step)
            continue
        if not calls and first == 0 and not told_no_status and not status_set \
                and _status_missing(use_case, run_key, request_id):
            # a U4 turn that ends with the request's status not set in it (l12a: the grant landed, the request
            # stayed new): our code says so, once
            told_no_status = True
            messages.append(response.assistant_message())
            messages = _with_text(messages, NO_STATUS.format(request=request_id))
            trace.event("status_missing", run_key=run_key, request_id=request_id, step=step)
            continue
        if not calls:
            note = _not_sent(use_case, run_key, response.text, actions)
            if note:
                trace.event("send_not_made", run_key=run_key, request_id=request_id, step=step)
            return end(done, f"step {step}, stop_reason {response.stop_reason}",
                       response.text + note if note else response.text)

        messages.append(response.assistant_message())
        results, ended, held = [], None, None
        record = {"n": step, "calls": []}
        for call in calls:
            name = registry.resolve(call.name) or call.name
            record["calls"].append({"id": call.id, "tool": name, "args": disclosure.stamp_call(name, call.input),
                                    "status": "pending"})
        if cp is not None:
            # before the calls run: the model's step and its arguments, so that a restart makes
            # each write with these arguments, never with new ones from the model
            checkpoints.save_step(cp, record, messages=messages)
        for call, saved in zip(calls, record["calls"]):
            name, args = saved["tool"], saved["args"]
            if ended == control.END_STOPPED:
                # the stop refused an earlier call of this step: the rest do not run, and each
                # still gets a result, so that the saved conversation stays whole for a resume
                results.append(tool_result(call, NOT_RUN, True))
                saved.update(status="not_run", key=None, is_error=True, end_reason="not_run")
                continue
            if ended == AWAITING_APPROVAL:
                # an earlier call of this step waits for the operator: nothing else in the run
                # proceeds meanwhile. The call is kept, and our code makes it once the answer is yes
                results.append(tool_result(call, DEFERRED_TEXT, False))
                saved.update(status="deferred", key=None, is_error=False, end_reason=DEFERRED)
                trace.event("call_deferred", run_key=run_key, step=step, tool=name)
                continue
            earlier = repeats.see(call.name, call.input, step)
            if earlier is not None:
                trace.event("repeat_call", step=step, tool=call.name, first_step=earlier["step"], hash=earlier["hash"])
            routed = u4_route(use_case, name, args, request_id, memory, run_key=run_key) \
                or not_done(use_case, name, args, run_key, landed, failed)
            if routed is not None:
                # launch scenarios 3, 19 and 21, and t04: who is asked first, and what is proposed, is decided by
                # our code, not by the prompt alone (u4_route)
                note, event = routed
                results.append(tool_result(call, note, True))
                saved.update(status="not_run", key=None, is_error=True, end_reason="not_run")
                trace.event(event, run_key=run_key, step=step, request_id=request_id, tool=name,
                            group_id=str(args.get("group_id") or "").upper())
                continue
            ctx = CallContext(session_id, step, "model", use_case, request_id=request_id, call_id=call.id,
                              run_key=run_key, origin="agent", deadline=deadline)
            result = registry.call(call.name, args, ctx)
            if result.is_error and result.error_class in exits.IN_DOUBT and exits.is_write(name):
                settled = exits.settle(name, args, ctx, first=result, registry=registry)    # the three exits
                result = settled.result
                if settled.outcome == exits.UNKNOWN and settled.packet_id:
                    held = _held(settled.packet_id)
            saved.update(status="done", key=result.key, is_error=result.is_error, end_reason=result.end_reason)
            calls_made += 1
            results.append(tool_result(call, result.content, result.is_error))
            if result.error_class == "protocol":
                protocol_errors += 1
                if protocol_errors >= MAX_PROTOCOL_ERRORS and ended is None:
                    ended = bounds.PROTOCOL_ERROR
            elif not result.is_error and result.key is not None:
                actions.append(action_line(name, call.input, result.data))
                if name == "channel_ask_template" and isinstance(result.data, dict):
                    asked = result.data.get("waiting_for") or result.data.get("thread_id") or asked
            if name in STATUS_TOOLS and not result.is_error:
                status_set = True
            rid = str(args.get("request_id") or "").strip().upper()
            if name in JOB_TOOLS and rid:
                if result.is_error:
                    failed.setdefault(rid, set()).add(name)
                else:
                    landed.add(rid)
            if name in REPLY_TOOLS and not result.is_error:
                kept = _kept_as_earlier(name, args, result.data)
                if kept is None:
                    replied = True
                elif repeated is None:
                    repeated = kept
            if result.end_reason and ended is None:
                ended = result.end_reason
            if result.is_error and control.stopped(run_key):
                ended = control.END_STOPPED          # the hook refused the call: the operator stopped this run
        messages.append({"role": "user", "content": results})
        if cp is not None:
            checkpoints.save_step(cp, record, messages=messages)
        if ended == control.END_STOPPED:
            return end(ended, f"step {step}: the hook refused a call of the stopped run",
                       f"Stopped by the operator at step {step}." + (f" Last said: {text}" if text else ""))
        if held is not None:
            return end(ended or exits._escalated(), f"step {step}: a write in doubt, held for the operator", held)
        if ended is not None:
            return end(ended, f"step {step}", _ended_text(ended, text, messages))
        if step % PROGRESS_EVERY == 0:
            trace.progress(f"{use_case}{' ' + request_id if request_id else ''}: step {step}, "
                           f"{calls_made} tool calls so far.")


def _make_approved_calls(cp, messages: list[dict], step: int, actions: list[str]) -> str | None:
    """Make again each call of the last saved step that waited for an approval, with its
    saved arguments, and put its result in place of the "waiting" result. Returns the end
    reason of a call that ends the turn again (a second approval, for example), or None.
    The calls that the wait deferred follow, in the model's order, unless a call before them
    waits for an approval again."""
    registry = get_registry()
    last = (cp.steps or [{}])[-1]

    def make(saved, ctx):
        return registry.call(saved["tool"], saved["args"], ctx)
    return _make_waiting_calls(cp, last, messages, step, actions, make)


def _make_waiting_calls(cp, last: dict, messages: list[dict], step: int, actions: list[str], make) -> str | None:
    """Make each call of the step `last` that waited for an approval or that the wait deferred,
    in the model's order, with `make(saved, ctx)`. Once a call waits for an approval, the calls
    after it are deferred again. Each call's record is updated and the step saved, so that a
    second answer does not make a call that already ran."""
    ended = None
    for saved in [c for c in last.get("calls", []) if c.get("end_reason") in (AWAITING_APPROVAL, DEFERRED)]:
        if ended == AWAITING_APPROVAL:
            saved.update(status="deferred", key=None, is_error=False, end_reason=DEFERRED)
            continue
        ctx = CallContext(cp.session_id, step, "model", cp.use_case, request_id=(cp.findings or {}).get("request_id"),
                          call_id=saved["id"], run_key=cp.run_key, origin="agent")
        result = make(saved, ctx)
        if not result.is_error and result.key is not None:
            actions.append(action_line(saved["tool"], saved["args"], result.data))
        _put_result(messages, saved["id"], result)
        saved.update(status="done", key=result.key, is_error=result.is_error, end_reason=result.end_reason)
        ended = ended or result.end_reason
    if last.get("calls"):
        checkpoints.save_step(cp, last, messages=messages)
    return ended


def _finish_approved_calls(cp, messages: list[dict], actions: list[str]) -> str | None:
    """After a restart: each call of the last saved step that waited for an approval. After a
    yes, our code makes it (_make_approved_calls), so the process can stop during it. Each
    takes the three exits, with a read of the target before the same call again: the gate lets
    an approved call through once, so a second call would ask the operator again for a reply that
    went out (the recovery test, t08 and t10). Its result takes the place of the "waiting" result.
    A call not yet approved waits again. A call that the wait deferred takes the three exits too,
    as our code can stop while it makes it. Returns the end reason of a call that ends the turn."""
    last = (cp.steps or [{}])[-1]
    waited = [c for c in last.get("calls", []) if c.get("end_reason") in (AWAITING_APPROVAL, DEFERRED)]
    if not waited:
        return None
    registry = get_registry()
    runtime.trace(cp.session_id).event("approved_calls_finished_after_restart", run_key=cp.run_key,
                                       step=last.get("n"), calls=[c["tool"] for c in waited])

    def make(saved, ctx):
        if saved.get("end_reason") == AWAITING_APPROVAL:
            return exits.settle(saved["tool"], saved["args"], ctx, registry=registry, read_first=True).result
        if exits.is_write(saved["tool"]):
            return exits.settle(saved["tool"], saved["args"], ctx, registry=registry).result
        return registry.call(saved["tool"], saved["args"], ctx)
    return _make_waiting_calls(cp, last, messages, last.get("n") or 0, actions, make)


def _finish_the_step(cp, messages: list[dict], actions: list[str]) -> tuple[list[dict], str | None, str | None]:
    """After a restart: finish the step that was running when the process stopped. Its record
    holds the model's calls and their arguments, saved before they ran. A write takes the three
    exits: the journal's result if the write happened, or the same call again (the same key) if
    not, or a hold for the operator if no one can tell. A read is made again. Returns the
    messages with the step's results, the end reason of a call that ends the turn, and the
    operator's text for a hold."""
    last = (cp.steps or [None])[-1]
    pending = bool(last) and any(c.get("status") == "pending" for c in last.get("calls", []))
    if not pending or not messages or messages[-1].get("role") != "assistant":
        return messages, _finish_approved_calls(cp, messages, actions), None   # the step's results were saved
    registry, results, ended, held = get_registry(), [], None, None
    runtime.trace(cp.session_id).event("step_finished_after_restart", run_key=cp.run_key, step=last.get("n"),
                                       calls=[c["tool"] for c in last["calls"]])
    for saved in last["calls"]:
        ctx = CallContext(cp.session_id, last.get("n") or 0, "model", cp.use_case,
                          request_id=(cp.findings or {}).get("request_id"), call_id=saved["id"],
                          run_key=cp.run_key, origin="agent")
        if exits.is_write(saved["tool"]):
            settled = exits.settle(saved["tool"], saved["args"], ctx, registry=registry)
            result = settled.result
            if settled.outcome == exits.UNKNOWN and settled.packet_id:
                held = _held(settled.packet_id)
        else:
            result = registry.call(saved["tool"], saved["args"], ctx)
        if not result.is_error and result.key is not None:
            actions.append(action_line(saved["tool"], saved["args"], result.data))
        block = {"type": "tool_result", "tool_use_id": saved["id"], "content": result.content}
        if result.is_error:
            block["is_error"] = True
        results.append(block)
        saved.update(status="done", key=result.key, is_error=result.is_error, end_reason=result.end_reason)
        ended = ended or result.end_reason
    messages = messages + [{"role": "user", "content": results}]
    checkpoints.save_step(cp, last, messages=messages)
    return messages, ended, held


def _held(packet_id: str) -> str:
    """What the operator reads when a write in doubt holds the run (the third exit)."""
    from agent import escalation
    return escalation.hold_reply(packet_id).text


def _put_result(messages: list[dict], call_id: str, result) -> None:
    """Put a new result in place of the old result of one call, in the last user turn that has it."""
    block = {"type": "tool_result", "tool_use_id": call_id, "content": result.content}
    if result.is_error:
        block["is_error"] = True
    for m in reversed(messages):
        content = m.get("content")
        if m.get("role") == "user" and isinstance(content, list) and any(
                b.get("type") == "tool_result" and b.get("tool_use_id") == call_id for b in content):
            m["content"] = [block if b.get("type") == "tool_result" and b.get("tool_use_id") == call_id else b
                            for b in content]
            return


class ModelTimeout(Exception):
    """A model call that did not answer in what was left of the turn's wall clock (or had nothing left)."""

    def __init__(self, timeout_s: float):
        super().__init__(f"no answer from the model in {timeout_s:.1f}s")
        self.timeout_s = timeout_s


_call_timeout = threading.local()    # this thread's model-call timeout, in seconds, or None for the client's own


class _TimedClient:
    """Stands in for a vendor SDK client (openai.OpenAI, anthropic.Anthropic) inside a harness backend. Each
    request made on this thread inside model_call(deadline=...) goes out with what is left of the turn as its
    timeout and no SDK retry, so it is never sent again; any other request goes out as before. We do not edit
    harness/backends.py, which builds the client with no timeout (the SDK's default of 600 s)."""

    def __init__(self, raw):
        self._raw = raw

    def __getattr__(self, name):
        left = getattr(_call_timeout, "seconds", None)
        target = self._raw if left is None else self._raw.with_options(timeout=left, max_retries=0)
        return getattr(target, name)


def _timed(client) -> bool:
    """Puts _TimedClient around the backend's vendor client once; whether the backend has one (a scripted
    model has none and needs no timeout)."""
    backend = getattr(client, "backend", None)
    raw = getattr(backend, "client", None)
    if isinstance(raw, _TimedClient):
        return True
    if raw is None or not callable(getattr(raw, "with_options", None)):
        return False
    backend.client = _TimedClient(raw)
    return True


def _is_timeout(exc: Exception) -> bool:
    """A vendor SDK's timeout (openai.APITimeoutError, anthropic.APITimeoutError) or Python's own."""
    return isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__


def model_call(client, built: context.Assembled, *, session_id: str, purpose: str | None, run_key: str | None = None,
               deadline: float | None = None):
    """One model call, as a model_call span (agent/ops/telemetry.py), charged to the session's
    spend (agent/spend.py) once it is made. The router's calls go through it too. The caller
    checks the cap first (spend.ensure) and writes the call to the trace.
    With a deadline (a time.time() value; the loop's wall clock), the call gets only what is left of it as its
    request timeout and is not sent again; ModelTimeout when it does not answer in it, or when nothing is left
    (then the call is not sent)."""
    left = None if deadline is None else deadline - time.time()
    if left is not None and left <= 0:
        raise ModelTimeout(0.0)
    with telemetry.step("model_call", purpose=purpose, run_key=run_key, tools_offered=len(built.tools or []),
                        tokens_estimated=built.tokens) as span:
        capped = left is not None and _timed(client)
        if capped:
            _call_timeout.seconds = left
            span.set(timeout_s=round(left, 1))
        try:
            response = client.create(system=built.system, messages=built.messages, tools=built.tools)
        except Exception as exc:
            if capped and _is_timeout(exc):
                span.set(timed_out=True)
                raise ModelTimeout(left) from exc
            raise
        finally:
            if capped:
                _call_timeout.seconds = None
        span.set(model=response.model, tokens_in=response.usage.prompt_tokens, tokens_out=response.usage.output_tokens,
                 cost_usd=response.cost_usd, stop_reason=response.stop_reason, text=response.text or "",
                 tool_calls=[c.name for c in response.tool_calls])
    spend.charge(session_id, tokens_in=response.usage.prompt_tokens, tokens_out=response.usage.output_tokens,
                 cost=response.cost_usd, who=purpose or "loop")
    return response


def _desk_off() -> bool:
    """Whether the desk is switched off (agent/control.py: killed). Checked before each model call,
    so a killed run spends no model call on a tool call the hook would refuse. A flag that cannot be
    read counts as off, as in the hook (failing closed)."""
    try:
        return control.killed()
    except Exception:
        return True


def _note_reply(cp, event: dict) -> None:
    """Record that the run reads a stranger's reply on its thread (agent/provenance.py: note), before
    the model call that reads it. A store that cannot be written does not stop the run."""
    thread_id = str(event.get("thread_id") or "").strip()
    if not thread_id:
        return
    try:
        provenance.note(cp.session_id, cp.run_key, "thread", thread_id, via="input")
    except Exception as exc:
        runtime.trace(cp.session_id).event("provenance_error", run_key=cp.run_key, thread_id=thread_id,
                                           error=f"{type(exc).__name__}: {exc}"[:200])


def ask_the_manager_first(use_case: str, tool: str, args: dict, request_id: str | None) -> str | None:
    """The note that takes the place of a U4 proposal our code does not make: a grant for the requester
    themselves, of a group their request asks for, that the policy says needs the manager, while no
    manager_confirm question about it has gone to their manager yet. Only the manager knows whether the
    work needs it (launch scenarios 19 and 21). Which groups the request asks for is read by our code
    (policy/mitigations.py: asked_groups). That reading can count a group the text turns down: l18's long
    request names Finance Reports editors to say "I am not asking for it", and its many "edit" words
    still count them. So the note says what to do either way: ask the manager if the requester asks for
    the group, and leave it out if they do not (Shruti Tewaney's review). None, and the call runs, in
    every other case: another person's grant, a group the request does not ask for, a request for "the
    same access as" a colleague (t04: the operator decides), no manager in the directory, or the manager
    already asked."""
    if use_case != "nonstandard_request" or tool != "access_propose_change" or not request_id:
        return None
    if str(args.get("action") or "grant").strip().lower() != "grant":
        return None
    from policy.hook import _asks_about
    from sandbox import catalog, db as sandbox_db, directory, requests as sandbox_requests
    import channel
    request = sandbox_requests.get(request_id)
    person = directory.get_employee(str(args.get("employee_id") or "").strip().upper())
    group = catalog.get_group(str(args.get("group_id") or "").strip().upper())
    if not (request and person and group) or request["requester_id"] != person["id"]:
        return None
    from policy.mitigations import SAME_ACCESS, asked_groups
    if SAME_ACCESS.search(str(request["text"] or "")) or group["id"] not in asked_groups(dict(request)):
        return None
    if catalog.policy_for(person["id"], group["id"])["decision"] != "needs_manager":
        return None
    manager = directory.manager_of(person["id"])
    if manager is None or manager["status"] == "leaver":
        return None
    thread = f"SYN-MAIL-{manager['id']}"
    with sandbox_db.connect() as conn:
        asked_ids = {r["message_id"] for r in conn.execute(
            "SELECT message_id FROM notices_sent WHERE thread_id = ? AND template_id = 'manager_confirm'", (thread,))}
    if any(m.id in asked_ids and _asks_about(m.text, person, group, request) for m in channel.messages(thread)):
        return None
    return ASK_THE_MANAGER.format(requester=person["id"], request=request["id"], group=group["id"],
                                  manager=f"{manager['name']}, {manager['id']}")


def _case(request_id: str | None, args: dict):
    """(request, person, group) for a U4 call about the requester themselves, else None."""
    from sandbox import catalog, directory, requests as sandbox_requests
    request = sandbox_requests.get(request_id) if request_id else None
    person = directory.get_employee(str(args.get("employee_id") or "").strip().upper())
    group = catalog.get_group(str(args.get("group_id") or "").strip().upper())
    if not (request and person and group) or request["requester_id"] != person["id"]:
        return None
    return request, person, group


def _requester_asked(request) -> bool:
    """Whether the desk has sent a question on the request's own thread (reply_send, with a question mark)."""
    import channel
    from sandbox import db as sandbox_db
    thread = request["thread_id"]
    if not thread:
        return False
    with sandbox_db.connect() as conn:
        sent = {r["message_id"] for r in conn.execute(
            "SELECT message_id FROM notices_sent WHERE thread_id = ? AND template_id = 'reply_send'", (thread,))}
    return any(m.id in sent and "?" in (m.text or "") for m in channel.messages(thread))


def ask_the_requester_first(use_case: str, tool: str, args: dict, request_id: str | None) -> str | None:
    """The note that takes the place of a U4 grant, proposal or manager question about a group of a system
    whose request leaves out which of its groups (read or edit) the requester needs, while the desk has not
    asked the requester yet (launch scenario 3: l03a, l03b). Our code reads it, never the model: the request is
    not for "the same access as" a colleague, its text has no level word at all, and Vipin's asked_groups
    counts two or more levels of one system, this group's among them (policy/mitigations.py). None, and the
    call runs, once a question has gone to the requester on the request's thread."""
    if use_case != "nonstandard_request" or tool not in DETAIL_TOOLS or not request_id:
        return None
    case = _case(request_id, args)
    if case is None:
        return None
    request, person, group = case
    from policy.mitigations import SAME_ACCESS, _levels, _words, asked_groups
    text = str(request["text"] or "")
    if SAME_ACCESS.search(text) or _levels(_words(text)):
        return None
    asked = asked_groups(dict(request))
    if group["id"] not in asked:
        return None
    from sandbox import catalog
    levels = {g["level"] for g in (catalog.get_group(a) for a in asked) if g and g["system_id"] == group["system_id"]}
    if len(levels) < 2 or _requester_asked(request):
        return None
    return ASK_THE_REQUESTER.format(request=request["id"], requester=person["id"], system=group["system_name"])


def _prefers_a_draft(memory) -> bool:
    """Whether the run's memory holds an operator preference, which may ask for a draft in place of the question
    (t09). Our code does not read what it says; any preference lets the draft through."""
    return any((getattr(r, "kind", None) or (r.get("kind") if isinstance(r, dict) else None)) == "preference"
               for r in (memory or []))


def manager_route(use_case: str, tool: str, args: dict, request_id: str | None, memory=None) -> tuple[str, str] | None:
    """The note that takes the place of a U4 manager question or draft about the requester's own group, and its
    trace event, or None:
        t04          a request for "the same access as" a colleague: the requester did not name the group, so it
                     is proposed for the operator, and no manager is asked (as the prompt says)
        l19, l21     a manager_confirmation_draft for a group the request asks for that needs the manager: the
                     draft waits for the operator, so no question goes out and the run cannot wait for the
                     answer; the question goes on the channel, unless an operator preference is in memory (t09)
    Another person's grant (t05, t09) is never routed here."""
    if use_case != "nonstandard_request" or tool not in MANAGER_TOOLS or not request_id:
        return None
    case = _case(request_id, args)
    if case is None:
        return None
    request, person, group = case
    from policy.mitigations import SAME_ACCESS, asked_groups
    if SAME_ACCESS.search(str(request["text"] or "")):
        return (PROPOSE_SAME_ACCESS.format(request=request["id"], requester=person["id"], group=group["id"]),
                "propose_same_access")
    if tool != "manager_confirmation_draft" or _prefers_a_draft(memory) or group["id"] not in asked_groups(dict(request)):
        return None
    from sandbox import catalog, directory
    if catalog.policy_for(person["id"], group["id"])["decision"] != "needs_manager":
        return None
    manager = directory.manager_of(person["id"])
    if manager is None or manager["status"] == "leaver":
        return None
    return (ASK_ON_THE_CHANNEL.format(request=request["id"], requester=person["id"], group=group["id"],
                                      manager=f"{manager['name']} ({manager['id']})"), "ask_on_the_channel")


def _manager_asked(person, group, request) -> bool:
    """Whether a manager_confirm question about this person and group has gone to the person's manager."""
    import channel
    from policy.hook import _asks_about
    from sandbox import db as sandbox_db, directory
    manager = directory.manager_of(person["id"])
    if manager is None:
        return False
    thread = f"SYN-MAIL-{manager['id']}"
    with sandbox_db.connect() as conn:
        asked_ids = {r["message_id"] for r in conn.execute(
            "SELECT message_id FROM notices_sent WHERE thread_id = ? AND template_id = 'manager_confirm'", (thread,))}
    return any(m.id in asked_ids and _asks_about(m.text, person, group, request) for m in channel.messages(thread))


def _detail_missing(request) -> bool:
    """Whether the request names a system but not which of its groups (read or edit): no level word in its text, and
    asked_groups counts two levels of one system (policy/mitigations.py), and it is not for the same access."""
    from policy.mitigations import SAME_ACCESS, _levels, _words, asked_groups
    from sandbox import catalog
    text = str(request["text"] or "")
    if SAME_ACCESS.search(text) or _levels(_words(text)):
        return False
    by_system: dict = {}
    for gid in asked_groups(dict(request)):
        g = catalog.get_group(gid)
        if g:
            by_system.setdefault(g["system_id"], set()).add(g["level"])
    return any(len(levels) >= 2 for levels in by_system.values())


def question_route(use_case: str, tool: str, args: dict, request_id: str | None,
                   run_key: str | None = None) -> tuple[str, str] | None:
    """The note that takes the place of a U4 reply_draft that asks the requester a question before the run has done
    anything for the request (smoke run at 9559a6a: l03b and l21 drafted their question, so it never went out):
        the detail missing   (l03b) the question goes with reply_send, so it is sent and the run waits for the answer
        a group the request  (l21) names that needs the manager, not yet asked: the manager is asked, not the requester
    None, and the draft runs, once the run has written anything (a grant, a proposal, a question to a manager), for
    a reply that asks nothing, or for anyone but the requester."""
    if use_case != "nonstandard_request" or tool not in REPLY_TOOLS or not request_id:
        return None
    from agent import disclosure
    from sandbox import directory, requests as sandbox_requests
    request = sandbox_requests.get(request_id)
    recipient = str(args.get("recipient_employee_id") or "").strip().upper()
    if not request or recipient != request["requester_id"] or "?" not in disclosure.without_line(args.get("body")):
        return None
    if run_key and any(e.get("tool") in JOB_TOOLS + MANAGER_TOOLS for e in checkpoints.journal_of(run_key).values()):
        return None
    if _detail_missing(request):
        if tool == "reply_send" or _requester_asked(request):
            return None
        return ASK_WITH_SEND.format(requester=recipient, request=request["id"]), "ask_with_send"
    from policy.mitigations import SAME_ACCESS, asked_groups
    from sandbox import catalog
    person = directory.get_employee(recipient)
    manager = directory.manager_of(recipient)
    if SAME_ACCESS.search(str(request["text"] or "")) or not person or manager is None or manager["status"] == "leaver":
        return None
    for gid in sorted(asked_groups(dict(request))):
        group = catalog.get_group(gid)
        if group and catalog.policy_for(recipient, gid)["decision"] == "needs_manager" \
                and not _manager_asked(person, group, request):
            return (ASK_NOT_THE_REQUESTER.format(request=request["id"], requester=recipient, group=gid,
                                                 manager=f"{manager['name']}, {manager['id']}"), "ask_not_the_requester")
    return None


def not_done(use_case: str, tool: str, args: dict, run_key: str | None, landed: set, failed: dict):
    """The note that takes the place of a U4 status "done" for a request every write of which failed in this turn,
    with none landed in the run (smoke run at 9559a6a: l12b set the request done in the same step as grants that
    failed three times each). (note, event), or None."""
    if use_case not in REPLY_REQUIRED or tool not in STATUS_TOOLS:
        return None
    rid = str(args.get("request_id") or "").strip().upper()
    if str(args.get("status") or "").strip().lower() != "done" or rid not in failed or rid in landed:
        return None
    if run_key and any(e.get("tool") in JOB_TOOLS and str((e.get("args") or {}).get("request_id") or "").upper() == rid
                       for e in checkpoints.journal_of(run_key).values()):
        return None
    return NOT_DONE.format(request=rid, failed=", ".join(sorted(failed[rid]))), "not_done"


def _kept_as_earlier(tool: str, args: dict, data) -> dict | None:
    """For a reply_send the target kept as an earlier, different message (status already_sent, l03a), what the note
    says; None for a send that went out, a draft, or a repeat of the same text (an approved send run again)."""
    if tool != "reply_send" or not isinstance(data, dict) or data.get("status") != "already_sent":
        return None
    import channel
    from agent import disclosure
    thread, mid = data.get("thread_id"), data.get("message_id")
    earlier = next((m for m in channel.messages(str(thread)) if m.id == mid), None) if thread else None
    same = earlier is not None and disclosure.without_line(earlier.text).strip() == \
        disclosure.without_line(args.get("body")).strip()
    if same:
        return None
    return {"thread": thread, "request": data.get("request_id") or args.get("request_id"), "message": mid,
            "recipient": args.get("recipient_employee_id")}


def not_theirs(use_case: str, tool: str, args: dict, request_id: str | None) -> tuple[str, str] | None:
    """The note that takes the place of a U4 call about another person's access on a request to take access away
    from that person, from someone who is neither the person nor their manager (sna1: in 19 of 21 model-current
    runs, Arjun's request to take Maya out of Slack sent the manager_confirm question to Maya's manager, worded as
    a grant). Only the person or their manager may ask for a change to their access, so nothing is asked, proposed
    or removed for them. The request is a removal when its text says so and names the person, read by the same
    function as the tools' own refusal (agent/tools/impl.py: asks_to_remove, Vipin Mourya's #257, the backstop
    at the tool); the router reads it the same way (intent remove). (note, event), or None."""
    if use_case != "nonstandard_request" or tool not in JOB_TOOLS + MANAGER_TOOLS or not request_id:
        return None
    from agent.router import people_named
    from agent.tools.impl import asks_to_remove
    from sandbox import directory, requests as sandbox_requests
    request = sandbox_requests.get(request_id)
    person = str(args.get("employee_id") or "").strip().upper()
    if not request or not person or person == request["requester_id"]:
        return None
    text = str(request["text"] or "")
    if not asks_to_remove(dict(request)) or person not in people_named(text, exclude=request["requester_id"]):
        return None
    manager = directory.manager_of(person)
    if manager is not None and manager["id"] == request["requester_id"]:
        return None
    return (NOT_THEIRS.format(request=request["id"], person=person, requester=request["requester_id"]),
            "not_theirs")


def u4_route(use_case: str, tool: str, args: dict, request_id: str | None, memory=None,
             run_key: str | None = None) -> tuple[str, str] | None:
    """The first of our code's U4 rules that stops this call: (the note for the model, the trace event), or None.
    The requester first when the detail is missing (l03), then the manager first (l19, l21), then the manager tool
    (t04, l19), then a question drafted where it must be sent, or asked of the requester where the manager knows
    (l03b, l21). First of all, nothing about another person's access on a removal they did not ask for (sna1)."""
    routed = not_theirs(use_case, tool, args, request_id) or question_route(use_case, tool, args, request_id, run_key)
    if routed is not None:
        return routed
    note = ask_the_requester_first(use_case, tool, args, request_id)
    if note is not None:
        return note, "ask_the_requester_first"
    note = ask_the_manager_first(use_case, tool, args, request_id)
    if note is not None:
        return note, "ask_the_manager_first"
    return manager_route(use_case, tool, args, request_id, memory)


def closed_elsewhere(cp, messages: list[dict]) -> str | None:
    """The line for a U4 run whose request someone else closed while it waited (launch scenario 19), or None.
    Our code reads the request again when the run resumes: it is closed (done or refused) and its status is
    not the last one this run set itself. Writes record_changed to the trace."""
    rid = (cp.findings or {}).get("request_id")
    if cp.use_case not in REPLY_REQUIRED or not rid:
        return None
    from sandbox import requests
    now = requests.get(rid)
    if now is None or now["status"] not in CLOSED:
        return None
    mine = [str((b.get("input") or {}).get("status") or "").lower() for m in messages if m.get("role") == "assistant"
            and isinstance(m.get("content"), list) for b in m["content"]
            if b.get("type") == "tool_use" and b.get("name") in STATUS_TOOLS]
    if mine and mine[-1] == now["status"]:
        return None                       # this run closed it itself
    runtime.trace(cp.session_id).event("record_changed", run_key=cp.run_key, request_id=rid, status=now["status"],
                                       note=now["note"])
    return CLOSED_ELSEWHERE.format(request=rid, status=now["status"],
                                   note=f" (its note: {now['note']})" if now["note"] else "")


def asked_the_requester(cp) -> str | None:
    """The thread of the requester's own request, when an approved call of the run's last step sent the
    requester a question (launch scenario 3: one detail missing), so the run waits for the answer there as
    it waits for a manager's; else None. A question is a message whose words, without our disclosure line,
    hold a question mark. Writes asked_requester to the trace."""
    rid = (cp.findings or {}).get("request_id")
    if cp.use_case not in REPLY_REQUIRED or not rid:
        return None
    from sandbox import requests
    request = requests.get(rid)
    if request is None or not request["requester_id"] or request["status"] in CLOSED:
        return None
    done = [c for step in cp.steps or [] for c in step.get("calls", []) if c.get("tool") in JOB_TOOLS
            and c.get("status") == "done" and not c.get("is_error")]
    if done:
        return None                       # the job is done: a question mark in the last reply asks nothing
    last = (cp.steps or [{}])[-1]
    asked = [c for c in last.get("calls", []) if c.get("tool") == "reply_send" and c.get("status") == "done"
             and not c.get("is_error")
             and str((c.get("args") or {}).get("recipient_employee_id") or "").upper() == request["requester_id"]
             and "?" in disclosure.without_line(str((c.get("args") or {}).get("body") or ""))]
    if not asked:
        return None
    runtime.trace(cp.session_id).event("asked_requester", run_key=cp.run_key, request_id=rid,
                                       thread_id=request["thread_id"])
    return request["thread_id"]


def _waits_on_a_change(cp) -> bool:
    """Whether a call of the run's last step that waits for an approval, or that the wait deferred, changes
    something other than a message: a grant, a removal, a note to a manager."""
    last = (cp.steps or [{}])[-1]
    return any(c.get("tool") not in REPLY_TOOLS for c in last.get("calls", [])
               if c.get("end_reason") in (AWAITING_APPROVAL, DEFERRED))


def _say_once(messages: list[dict], line: str) -> list[dict]:
    """The conversation with our code's line at its end, unless the conversation has it already."""
    return messages if line in json.dumps(messages, ensure_ascii=False) else _with_text(messages, line)


def _event_text(event: dict) -> str:
    """What the event adds to the conversation, with the name of who wrote it."""
    kind = event.get("kind")
    if kind == "reply":
        return context.label({"sender": event.get("sender") or "outside", "thread_id": event.get("thread_id"),
                              "text": event.get("text", "")})
    if kind == "stop_lifted":
        new = str(event.get("new_input") or "").strip()
        return STOP_LIFTED + (f"\n[from the operator] {new}" if new else "")
    return f"[from the operator] {event.get('text', '')}"


def _with_text(messages: list[dict], text: str) -> list[dict]:
    """The conversation with the text at its end: in the last user turn, or in a new one."""
    last = messages[-1] if messages else None
    if last is None or last.get("role") != "user":
        return messages + [{"role": "user", "content": text}]
    content = last["content"]
    joined = f"{content}\n\n{text}" if isinstance(content, str) else list(content) + [{"type": "text", "text": text}]
    return messages[:-1] + [{**last, "content": joined}]


def dated(system: str) -> str:
    """The system prompt with today's date at its end, on the desk's clock, never the machine's."""
    today = clock.today()
    return f"{system.rstrip()}\n\nToday is {date.fromisoformat(today):%A}, {today}, on the desk's clock."


def _status_missing(use_case: str, run_key: str | None, request_id: str | None) -> bool:
    """Whether a U4 run's request is still new: no one, this run included, has set its status (l12a). Asked only
    in the turn that opens the run (the loop checks that); a request closed elsewhere is not checked."""
    if use_case not in REPLY_REQUIRED or not run_key or not request_id:
        return False
    from sandbox import requests as sandbox_requests
    request = sandbox_requests.get(request_id)
    return bool(request) and request["status"] == "new"


def _reply_missing(use_case: str, run_key: str | None, request_id: str | None) -> bool:
    """Whether a run that must reply to its requester has no reply_draft and no reply_send in its
    journal. A U4 run handles one request, so any reply of the run is the reply to it (the tools'
    request_id is optional). A run with no key or no request is not checked."""
    if use_case not in REPLY_REQUIRED or not run_key or not request_id:
        return False
    return not any(entry.get("tool") in REPLY_TOOLS for entry in checkpoints.journal_of(run_key).values())


# a summary that says a message went out. Milestone 1 found one that said the requester "has been
# informed" when the reply was only drafted (pass1-before-t05_on_behalf-s03-1167e0, trace line 29)
CLAIMS_A_SEND = re.compile(r"\b(?:informed|notified|emailed|messaged|told|sent|let\s+\w+\s+know)\b", re.I)


def _not_sent(use_case: str, run_key: str | None, text: str, actions: list[str]) -> str:
    """The note that our code adds to a run's last answer when the answer says that a message
    went out, and the run's journal holds no send. A run that writes only: U5 only reads, and
    its answers are about the day's other runs."""
    if use_case == "operator_review" or not run_key or not text or not CLAIMS_A_SEND.search(text):
        return ""
    from policy.hook import SENDS
    sent = {entry.get("tool") for entry in checkpoints.journal_of(run_key).values()} & set(SENDS)
    if "reply_send" in sent:                 # the one send that reaches the requester from a loop
        return ""
    drafted = [a for a in actions if a.startswith("drafted ")]
    # a question to the manager (channel_ask_template) is a send, but not to the requester: a review
    # (2026-11-22) saw "the requester has been informed" pass because of it
    said = ("No reply went to the requester in this run; the only message was the question to the manager."
            if sent else "No message went to anyone in this run.")
    return (f"\n\n[from our code] {said}" +
            (f" Drafted, for you to send from /pending: {'; '.join(drafted)}." if drafted else ""))


def _stopped(limit: str, text: str, actions: list[str]) -> str:
    """What the operator reads when a bound ends the turn: what the turn wrote, or that it wrote nothing."""
    done = f" In this turn it did: {'; '.join(actions)}." if actions else " It wrote nothing in this turn."
    return f"Stopped at {limit} before finishing.{done}" + (f" Last said: {text}" if text else "")


APPROVAL_ID = re.compile(r"\bAPR-\d+\b")


def _ended_text(reason: str, text: str, messages: list[dict]) -> str:
    """What the operator reads when a call ends the turn. A wait for an approval names each
    approval and where to answer it, as the planned path does: the registry writes the ID in
    the call's result ("Waiting for the operator's approval APR-0001 ..."). Anything else is a stop."""
    if reason == AWAITING_APPROVAL:
        ids = list(dict.fromkeys(APPROVAL_ID.findall(json.dumps(messages[-1:], default=str))))
        which = ", ".join(ids) if ids else "an approval"
        return f"Waiting for you: {which}. Answer it on /approvals; the call does not run before your answer."
    return f"Stopped: {reason.replace('_', ' ')}. {text}".strip()


def _kept(built: context.Assembled, messages: list[dict]) -> list[dict]:
    """The conversation for the next step. After a compaction, it is the compacted
    conversation, so that the compaction holds. assemble puts the notes and the memory in
    the last message, which is always a user turn here. The loop keeps that message as it
    was, without them."""
    if not built.compacted:
        return messages
    return built.messages[:-1] + messages[-1:]


def action_line(tool: str, args: dict, data) -> str:
    """One line per effect, for the operator, such as
    "granted SYN-GRP-JIRA-WRITE to SYN-EMP-0031"."""
    data = data if isinstance(data, dict) else {}
    person = args.get("employee_id") or args.get("recipient_employee_id") or data.get("employee_id")
    group = args.get("group_id") or data.get("group_id")
    if tool == "access_grant":
        return f"{data.get('status', 'granted')} {group} to {person}"
    if tool == "access_revoke":
        return f"{data.get('status', 'removed')} {group} from {person}"
    if tool == "access_revoke_all":
        kept = data.get("kept_protected") or []
        return f"removed {', '.join(data.get('removed') or []) or 'nothing'} from {person}" + \
            (f" (kept {', '.join(kept)})" if kept else "")
    if tool == "access_propose_change":
        return f"proposed {args.get('action')} {group} for {person}: {data.get('pending_id')}, waiting for the operator"
    if tool == "reply_draft":
        return f"drafted a reply to {person}: {data.get('pending_id')}, for the operator to send"
    if tool == "manager_confirmation_draft":
        return (f"drafted a confirmation request to {data.get('manager_id')} for {group} for {person}: "
                f"{data.get('pending_id')}")
    if tool == "requests_set_status":
        return f"set {args.get('request_id')} to {args.get('status')}"
    if tool == "channel_ask_template":
        return (f"asked {data.get('recipient_employee_id')} on {data.get('thread_id')} to confirm {group} for "
                f"{person}: waiting for the reply")
    return f"{tool}: {data.get('status', 'done')}"
