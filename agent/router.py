"""Routing: tell a new task from a question at the console, and send each request
to its use case's path (Lecture 1, slide 19).

Owner: Aman Panigrahi. Trusted data first (the thread, the requester's directory
record); a model call, traced as a step of its own, only where code cannot tell.
The switches control.<use_case> say which path each use case takes; U5 and U6 have only
the agent path, so their switches must say agent, and any other setting stops the turn.

An operator message. One model call (purpose "route_operator", no tools) answers
{"intent", "request_ids"}, seeing the session's last three messages. A message is a
new task when it asks us to act on requests or on the directory; it is a question
when it asks about work done or about the records. Code decides from the answer:

    process_requests   every new request, or the IDs named, each routed below
    bulk_change        U6: the planned executor if plan.bulk_change is "on", else the loop
    question           U5: the loop with read-only tools
    none               no run: the message only states a rule, which our code recorded

Before that call, our code answers a status question itself (launch scenario 4): a message
that names requests by ID, asks for their status ("what is the status of SYN-REQ-...?", "what
happened to ...?", "where does ... stand?") and asks for nothing else (no grant, removal, send or
other work word). A yes-or-no question ("is it still waiting?") goes to U5, whose answer says yes
or no, as s01's check reads it. The answer is a
lookup with the same steps every time, so it fails gate 1: no model call, a run of its own
(status_question) that reads the request, the grants and removals under it, its open pending
records and a run that waits on it, and says each as the records hold it. The switch
control.status_question set to agent sends such a message to the routing call, as before.

An answer that does not parse is a question: the read-only path is the safe default. Two
more answers become a question, because code checks them against the message:
  - process_requests with a request ID that the message does not name. The model took it
    from an earlier turn, so the message asks for no work on it.
  - none, when our code recorded no rule from this message.
When our code recorded a rule from the message (policy/limits.py), the routing call reads
that fact, so the rule alone is not taken for a bulk change.

A request. The thread says where it came from (our seed and channel set it):
SYN-HR-… is the HR feed, whose fixed fields our code parses (new_starter is U2;
contract_ended or leaver is U3; anything else goes to U4 with the operator told).
On an employee's thread the requester is the directory record our seed matched to the
sender's address. One model call (purpose "route_request", no tools) then describes
the request, whose text goes in labelled as the requester's and untrusted. Code sends
it to U1 only if every condition holds: the intent is a grant; the subject is the
requester (code compares IDs, and finds no other person of the directory in the text,
so "self" alone is never trusted); exactly one group is mentioned and it resolves to
exactly one group of the catalog; the role policy says birthright or allowed; and the
group needs no manager. Anything else goes to U4. The route is recorded on the request
(requests.route) and in the trace.

After an agent case, a request still new or in progress (the loop stopped at its
bound, or the model never set a status) is set to pending_operator by our code, and
the reply says so, so a later "process the requests" turn does not run it again.

Milestone 2. Each request, each question and each bulk change is one run
(agent/checkpoints.py). The router opens the run, gives its key to the path, and
saves the run when the turn ends (checkpoints.end_turn). If the operator stopped or
cancelled the run during the turn, and the run is not done, it is saved as stopped or
cancelled. resume() continues a saved run of the workflows or of the loop, after an
approval, a reply, /resume or the operator's answer to an escalation. The two routing calls are built with context.assemble (kind "router"). They
get no notes, and a call that cannot fit gives the safe route: a question, or U4.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import channel
from agent import (approvals, checkpoints, context, control, executor, inbox, loop, memory, provenance, session,
                   spend, workflows)
from agent import bounds
from agent.bounds import Bound
from agent.loop import LoopResult
from agent.registry import CallContext, get_registry
from harness import runtime
from harness.turns import Reply
from policy import limits, mitigations
from sandbox import catalog, clock, db, directory, requests

STANDARD_GRANT, ONBOARDING, OFFBOARDING = "standard_grant", "onboarding", "offboarding"
NONSTANDARD, OPERATOR_REVIEW, BULK_CHANGE = "nonstandard_request", "operator_review", "bulk_change"
STATUS_QUESTION = "status_question"     # a status question about named requests: plain code (scenario 4)
SECOND_QUESTION = "second_question"     # a grant with a question besides it goes to U4 (Pass 4, scenario 6)
# a question word in a sentence that ends with "?": the shape of a question besides the grant (Pass 4)
QUESTION_WORDS = re.compile(r"\b(?:which|what|how|when|who|whom|whose|whether|why|where)\b", re.I)
INTENTS = ("process_requests", "bulk_change", "question", "none")
NO_TASK = "I found no task in this message, so no run started. To give me one, say what to do."
# words that ask for the day's requests to be handled, which a message that states a rule can carry too
ASKS_FOR_WORK = re.compile(r"\b(?:handle|process|work on|deal with|go through|do)\b[^.?!\n]{0,40}"
                           r"(?:\brequests?\b|\bSYN-REQ-\d{4}\b)", re.I)
PROMPTS = Path(__file__).parent / "prompts"
BOUND = Bound()
HISTORY_TURNS = 3                       # earlier messages the operator router sees; U5's loop sees this many turns

READS = ["directory_get_employee", "directory_search_employees", "access_list_memberships", "catalog_search_groups",
         "policy_check_access", "requests_get", "requests_list_today"]
U4_WRITES = ["access_grant", "access_revoke", "access_propose_change", "reply_draft", "manager_confirmation_draft",
             "requests_set_status"]
TOOLS = {
    OPERATOR_REVIEW: READS + ["directory_list_contractors_ended"],
    # U4 asks the stranger who alone has the fact: the person's manager, on a request made on
    # someone else's behalf (Milestone 2, Part 1, task 5). After the manager's answer, it sends
    # the reply to the requester with reply_send, which the operator approves first (t10's
    # per-action approval); otherwise it drafts the reply. U6's loop asks no one and sends nothing.
    NONSTANDARD: READS + U4_WRITES + ["channel_ask_template", "reply_send"],
    BULK_CHANGE: READS + U4_WRITES + ["directory_list_contractors_ended", "access_revoke_all"],
}
# Offered to U4 only while mitigations.case_scope is off: with it on, the registry refuses it in U4
# (policy/mitigations.py), so the model is not offered a tool that can only be refused. U4 handles
# one request; U5 keeps the day's list (the security review: remove, then scope, then gate).
U4_DAY_LIST = "requests_list_today"

REQUEST_ID = re.compile(r"\bSYN-REQ-\d{4}\b", re.I)
EMPLOYEE_ID = re.compile(r"\bSYN-EMP-\d{4}\b", re.I)
GROUP_ID = re.compile(r"\bSYN-GRP-[A-Z0-9-]+\b", re.I)
SELF = ("self", "me", "myself", "i", "")
LEVELS = {"read": ("read-only", "read only", "readonly", "read", "reader", "readers", "viewer", "view"),
          "write": ("write", "writer", "writers", "edit", "editor", "editors"),
          "admin": ("admin", "administrator", "administrators")}
SYSTEM_ALIASES = {"SYN-SYS-SSO": ("sso",), "SYN-SYS-DWH": ("dwh",), "SYN-SYS-AWSPROD": ("aws prod", "aws"),
                  "SYN-SYS-LEGAL": ("legal hold",)}
HR_EVENTS = {"new_starter": ONBOARDING, "contract_ended": OFFBOARDING, "leaver": OFFBOARDING}
PROCESS_STOPPED = "process_stopped"     # the end reason of a read-only run that a stopped process cut
PAUSED_WORDS = {"stopped": "stopped (use /resume or /cancel)", "waiting_reply": "waiting for a reply",
                "waiting_approval": "waiting for your approval", "held": "held for a person"}


def tools_for(use_case: str) -> list[str]:
    """The tools a run of this use case is offered now. TOOLS stays the whole list, which the
    registry checks a call against when no offer is recorded (a call made again after a restart)."""
    tools = list(TOOLS[use_case])
    if use_case == NONSTANDARD and mitigations.on("case_scope"):
        tools = [t for t in tools if t != U4_DAY_LIST]
    return tools


def note_request(session_id: str, scope: str, request: dict) -> None:
    """Record that `scope` (a run key, or the session for the routing call) reads this request's
    own text in its input, before the model call that reads it (agent/provenance.py: note). A
    request from our own HR feed is not a stranger's words. The registry never sees this input,
    so without the note CallContext.untrusted and the scope query would miss it. A store that
    cannot be written does not stop the turn: the trace says so."""
    if not request.get("id") or request.get("source") in provenance.TRUSTED_REQUEST_SOURCES:
        return
    try:
        provenance.note(session_id, scope, "request", request["id"], via="input")
    except Exception as exc:
        runtime.trace(session_id).event("provenance_error", run_key=scope, request_id=request["id"],
                                        error=f"{type(exc).__name__}: {exc}"[:200])


@dataclass
class Route:
    use_case: str
    why: list[str] = field(default_factory=list)
    group_id: str | None = None                   # U1's group
    fields: dict = field(default_factory=dict)    # U2's and U3's HR fields
    note: str = ""                                # what the operator must be told about the routing


# -- the operator's message ---------------------------------------------------------------

def handle_operator(session_id: str, text: str, rule: str | None = None) -> Reply:
    """One operator message: a new task (process requests, a bulk change) or a
    question about work already done. First, each run of the session that a stopped
    process left as running carries on (_carry_on_crashed). `rule` names the rule that our
    code recorded from the message (agent/service.py), or is None."""
    earlier = session.history(session_id)[-HISTORY_TURNS:]
    # the runs past their deadline end first (no model call), so that the read below does not
    # list them as waiting. A new session then reads the store and the waiting runs: a crashed
    # run that carries on below calls the model, and no model call comes before this read
    ended = _past_deadline(session_id)
    first = _session_start(session_id) if not earlier else None
    carried = ended + _carry_on_crashed(session_id)
    session.add(session_id, "operator", text)
    asked = status_question(text) if runtime.switch(f"control.{STATUS_QUESTION}") == "workflow" else []
    if asked:
        runtime.trace(session_id).event("route", scope="operator", intent=STATUS_QUESTION, request_ids=asked,
                                        reason="our code: a status question about the requests it names")
        reply = _as_reply(_in_run(session_id, STATUS_QUESTION, text, lambda run_key: _status_run(asked, run_key)))
    else:
        intent, request_ids, reason = route_operator(session_id, text, earlier, rule=rule)
        runtime.trace(session_id).event("route", scope="operator", intent=intent, request_ids=request_ids,
                                        reason=reason)
        if intent == "process_requests":
            reply = process_requests(session_id, request_ids)
        elif intent == "bulk_change":
            reply = _as_reply(bulk_change(session_id, text))
        elif intent == "none" and rule and ASKS_FOR_WORK.search(text):
            # the message states a rule and asks for work too ("Please handle the new requests, but ask me
            # before you revoke anything"): our code recorded the rule, and the requests are handled under it
            runtime.trace(session_id).event("route", scope="operator", intent="process_requests",
                                            request_ids=request_ids, reason="our code: a rule, and work asked for")
            reply = process_requests(session_id, request_ids)
        elif intent == "none":
            reply = Reply(NO_TASK)
        else:
            _agent_path(OPERATOR_REVIEW)
            content = _with_history(session_id, text)
            subjects = _subjects(text)
            reply = _as_reply(_in_run(session_id, OPERATOR_REVIEW, content, lambda run_key: loop.run_loop(
                session_id, use_case=OPERATOR_REVIEW, system=_prompt(OPERATOR_REVIEW), user_content=content,
                tools=TOOLS[OPERATOR_REVIEW], bound=BOUND, run_key=run_key,
                memory=memory.for_call(session_id, subjects, OPERATOR_REVIEW, run_key=run_key)),
                notice=text, subjects=subjects))
    if first is not None:
        carried = [first, *carried]
    after = _after_turn(session_id)
    if after:
        reply = Reply("\n".join([reply.text, *(r.text for r in after)]).strip(),
                      list(reply.actions) + [a for r in after for a in r.actions],
                      reply.waiting_for or next((r.waiting_for for r in after if r.waiting_for), None))
    if carried:
        waits = [reply.waiting_for] + [r.waiting_for for r in carried]
        reply = Reply("\n".join([*(r.text for r in carried), reply.text]).strip(),
                      [a for r in carried for a in r.actions] + list(reply.actions),
                      next((w for w in waits if w), None))
    session.add(session_id, "agent", reply.text)
    return reply


# A status question (launch scenario 4): words that ask for a request's status, and none that ask for work.
# A yes-or-no question ("is SYN-REQ-0005 still waiting?") is not one: U5 answers it with a yes or a no.
_STATUS_WORDS = re.compile(r"\b(?:status|state of|what happened (?:to|with)|where (?:do(?:es)?|is|are)\b.{0,40}\bstand|"
                           r"how (?:do(?:es)?|is|are)\b.{0,40}\bstand(?:ing)?)\b", re.I | re.S)
_WORK_WORDS = re.compile(r"\b(?:grant|give|add|remove|revoke|approve|reject|send|reply|draft|process|handle|cancel|"
                         r"close|reopen|retry|redo|undo|roll ?back|rollback|stop|resume|propose|set|change|fix)\b", re.I)
STATUS_MAX_CHARS = 300                  # a longer message is more than a status question: the routing call reads it
STATUS_SAYS = {"new": "new, not started yet", "in_progress": "in progress", "done": "done",
               "partly_done": "partly done", "pending_operator": "left for you to decide", "refused": "refused"}


def status_question(text: str) -> list[str]:
    """The request IDs a status question names, in order, or [] when the message is not only that:
    no ID, no word that asks how a request stands, a word that asks for work, or too long."""
    ids = list(dict.fromkeys(m.upper() for m in REQUEST_ID.findall(text or "")))
    if not ids or len(text) > STATUS_MAX_CHARS or not _STATUS_WORDS.search(text) or _WORK_WORDS.search(text):
        return []
    return ids


def _status_run(request_ids: list[str], run_key: str) -> LoopResult:
    """The status question's run: read the records, say what they hold. No model call."""
    from agent.ops import telemetry
    with telemetry.step("state_read", run_key=run_key, what="requests, memberships, pending records, runs",
                        request_ids=request_ids):
        lines = [status_line(request_id) for request_id in request_ids]
    return LoopResult("\n".join(lines), [], bounds.ANSWERED, 0)


def status_line(request_id: str) -> str:
    """One request as the records hold it: its status, who sent it and when, its route and note; each
    grant and removal made under it; its open pending records; and a run that waits on it."""
    request = requests.get(request_id)
    if request is None:
        return f"{request_id}: no such request."
    person = directory.get_employee(request["requester_id"]) if request["requester_id"] else None
    sender = f"{person['name']} ({person['id']})" if person else request["thread_id"]
    line = (f"{request_id}: {STATUS_SAYS.get(request['status'], request['status'])}. From {sender}, received "
            f"{request['received_at']}" + (f", route {request['route']}" if request["route"] else "") + ".")
    if request["note"]:
        note = str(request["note"]).strip()
        line += f" Note: {note}" + ("" if note.endswith(".") else ".")
    with db.connect() as conn:
        granted = conn.execute("SELECT employee_id, group_id, granted_at FROM memberships WHERE request_id = ? "
                               "ORDER BY id", (request_id,)).fetchall()
        removed = conn.execute("SELECT employee_id, group_id, removed_at FROM memberships "
                               "WHERE removed_request_id = ? ORDER BY id", (request_id,)).fetchall()
        open_items = conn.execute("SELECT id, kind, employee_id, group_id FROM pending_actions WHERE request_id = ? "
                                  "AND status = 'open' ORDER BY id", (request_id,)).fetchall()
    done = ([f"granted {g['group_id']} to {g['employee_id']} at {g['granted_at']}" for g in granted]
            + [f"removed {r['group_id']} from {r['employee_id']} at {r['removed_at']}" for r in removed])
    line += f" Under it: {'; '.join(done)}." if done else " No grant or removal is recorded under it."
    if open_items:
        line += " Open on /pending: " + "; ".join(
            f"{p['id']} ({p['kind']}" + (f", {p['group_id']}" if p["group_id"] else "")
            + (f", for {p['employee_id']}" if p["employee_id"] else "") + ")" for p in open_items) + "."
    for cp in checkpoints.waiting():
        if (cp.findings or {}).get("request_id") == request_id:
            thread = (cp.waiting_for or {}).get("thread_id")
            line += (f" Run {cp.run_key} is {PAUSED_WORDS.get(cp.status, cp.status)}"
                     + (f" on {thread}" if thread else "") + ".")
    return line


def _session_start(session_id: str) -> Reply | None:
    """The first turn of a console session, before its first model call: read the memory
    store (memory.read_for_session writes memory_read) and the runs that still wait, and show
    the operator what was found, with each record's source and age. None when there is nothing.
    In a run.py run, only the runs of this run count."""
    stale = memory.out_of_date(session_id, purpose="session_start")      # launch scenario 21: the records win
    records = memory.read_for_session(session_id)
    in_run = runtime.current_run() is not None
    waits = [cp for cp in checkpoints.waiting() if not in_run or cp.session_id == session_id]
    runtime.trace(session_id).event("waiting_runs_read", purpose="session_start",
                                    runs=[{"run_key": cp.run_key, "status": cp.status,
                                           "thread_id": (cp.waiting_for or {}).get("thread_id")} for cp in waits])
    if not records and not waits and not stale:
        return None
    lines = []
    if records:
        lines.append("From earlier sessions, our memory holds:")
        lines += [f"- {memory.as_line(r)}" for r in records]
    if stale:
        lines.append("Out of date in our memory, so no run uses it:")
        lines += [f"- {memory.as_line(r)} ({r.stale})" for r in stale]
    if waits:
        lines.append("Runs that still wait:")
        lines += [f"- run {cp.run_key} ({cp.use_case}): {PAUSED_WORDS.get(cp.status, cp.status)}"
                  + (f" on {cp.waiting_for.get('thread_id')}" if (cp.waiting_for or {}).get("thread_id") else "")
                  for cp in waits]
    return Reply("\n".join(lines))


def _subjects(text: str) -> list[str]:
    """The people and groups that an operator's message names: by ID, or a person by full name."""
    ids = [i.upper() for i in (*EMPLOYEE_ID.findall(text), *GROUP_ID.findall(text))]
    return list(dict.fromkeys(ids + people_named(text, exclude="")))


def _after_turn(session_id: str) -> list[Reply]:
    """When the turn ends, the messages that came mid-task go on (inbox.after_turn): the
    replacement first, as a new message, with what the replaced run did and the /rollback that
    undoes it; then each message that waited, as a new message, in order. A message that was
    kept for a waiting run which ended before it read it is not acted on: it goes back to the
    operator, who decides whether it still holds (inbox.unread)."""
    out = [Reply(f"Run {said['run_key'].rpartition('#')[2]} ended ({said['end_reason'] or 'ended'}) before it read "
                 f"your message, so no run acted on it: \"{said['text']}\" Send it again if it still holds.")
           for said in inbox.unread(session_id)]
    for said in inbox.after_turn(session_id):
        if said["way"] == inbox.REPLACE:
            out.append(_what_it_did(said["run_key"]))
        # a rule in a queued message was recorded when the message came (agent/service.py)
        rule = "a rule when the message came" if limits.parse(said["text"]) is not None else None
        out.append(handle_operator(session_id, said["text"], rule=rule))
    return out


def _what_it_did(run_key: str) -> Reply:
    """What a replaced run wrote (its journal), newest last, so the operator can pick what to undo."""
    cp = checkpoints.load(run_key)
    done = [f"- {e['tool']} ({', '.join(f'{k}={v}' for k, v in sorted((e.get('args') or {}).items()) if k != 'body')})"
            for e in sorted((cp.completed if cp else {}).values(), key=lambda e: e.get("at") or "")]
    head = f"Run {run_key} stopped, because your message replaced its task."
    if not done:
        return Reply(f"{head} It wrote nothing.")
    run_no = run_key.rpartition("#")[2]
    picks = [control.describe(u) for u in control.undo_list(run_key)]
    return Reply("\n".join([f"{head} It had written:", *done, f"/rollback {run_no} undoes what can be undone.",
                            "Or pick what to undo, by its number, newest first:", *picks,
                            f"(/rollback {run_no} 1 undoes only number 1; the others stay.)"]))


def _past_deadline(session_id: str) -> list[Reply]:
    """The operator's next turn ends each run that waited for a stranger's reply past its
    deadline (bounds.REPLY_WORKING_DAYS on the sandbox's clock): it ends reply_deadline, its
    request goes to the operator (pending_operator), and the reply says so. In the app, a
    run of any console session counts; in a run.py run, only the runs of this run."""
    now, in_run, out = clock.now(), runtime.current_run() is not None, []
    for cp in checkpoints.waiting("reply"):
        deadline = (cp.waiting_for or {}).get("deadline")
        if (in_run and cp.session_id != session_id) or not deadline or now <= deadline:
            continue
        thread, rid = cp.waiting_for.get("thread_id"), (cp.findings or {}).get("request_id")
        runtime.trace(cp.session_id).event("reply_deadline", run_key=cp.run_key, thread_id=thread,
                                           deadline=deadline, now=now)
        checkpoints.end_turn(cp, bounds.REPLY_DEADLINE)
        left = _leave_for_operator(cp.session_id, rid, LoopResult("", [], bounds.REPLY_DEADLINE, cp.current_step or 0),
                                   cp.run_key, use_case=cp.use_case) if rid else ""
        out.append(Reply(f"Run {cp.run_no}{' for ' + rid if rid else ''} waited for a reply on {thread} until "
                         f"{deadline}, and none came, so it ended. {left}".strip(), [f"ended run {cp.run_key}"]))
    return out


def _carry_on_crashed(session_id: str) -> list[Reply]:
    """The operator's next turn in the session continues each run that a stopped process
    left as running (checkpoints.crashed): a crash, or a restart of the app. Nothing does
    this at start-up, so a person always starts it. A run in the exit mode (U5) only reads
    and saved no step, so it ends, and the operator asks again."""
    out = []
    for cp in checkpoints.crashed(session_id):
        runtime.trace(session_id).event("run_crashed", run_key=cp.run_key, use_case=cp.use_case,
                                        current_step=cp.current_step, process=cp.process)
        if checkpoints.mode_for(cp.use_case) == "exit":
            checkpoints.end_turn(cp, PROCESS_STOPPED)
            out.append(Reply(f"Run {cp.run_no} ({cp.use_case}) stopped when the process stopped. It only read, "
                             "so ask again if you still need its answer."))
        else:
            out.append(checkpoints.resume(cp.run_key, {"kind": "restart"}))
    return out


def _agent_path(use_case: str) -> None:
    """Read control.<use_case> for a use case that has only the agent path, and refuse
    any other setting rather than run a path the switch does not name."""
    path = runtime.switch(f"control.{use_case}")
    if path != "agent":
        raise ValueError(f"control.{use_case} is {path!r}, but {use_case} has only the agent path: "
                         "set it to agent in switches.yaml")


def route_operator(session_id: str, text: str, earlier: list[dict],
                   rule: str | None = None) -> tuple[str, list[str], str]:
    """(intent, request IDs, why), from one traced model call. Code checks the answer against
    the message: see the module's docstring."""
    past = "\n".join(f"{t['role']}: {t['text']}" for t in earlier) or "(none)"
    content = f"Earlier turns in this session:\n{past}\n\nThe operator's message:\n{text}"
    if rule:
        content += (f"\n\n[from our code] This message states a rule, and our code has recorded it as {rule}. "
                    "The rule is not a task.")
    built = context.assemble("router", system=_prompt("route_operator"), session_id=session_id, run_key=None,
                             task=content, history=[], tool_names=None)
    if built.unfit:
        return "question", [], "the routing call did not fit the context budget, so the read-only path"
    response = _model_call(session_id, built, "route_operator")
    answer = _json(response.text)
    intent = answer.get("intent") if isinstance(answer.get("intent"), str) else None
    if intent not in INTENTS:
        return "question", [], "the routing answer did not parse, so the read-only path"
    ids = [i.upper() for i in answer.get("request_ids") or [] if isinstance(i, str) and REQUEST_ID.fullmatch(i)]
    if intent == "none" and not rule:
        return "question", [], "no task in the answer, but our code recorded no rule, so the read-only path"
    if intent == "process_requests":
        named = [i.upper() for i in REQUEST_ID.findall(text)]
        if any(i not in named for i in ids):
            return "question", [], ("the routing answer named a request ID that the message does not name, "
                                    "so the read-only path")
        ids += [i for i in named if i not in ids]
    return intent, ids, "the routing call's answer"


def bulk_change(session_id: str, text: str) -> LoopResult:
    """U6: planned if plan.bulk_change is on, else the bounded loop."""
    _agent_path(BULK_CHANGE)
    if runtime.switch("plan.bulk_change") == "on":
        return _in_run(session_id, BULK_CHANGE, text,
                       lambda run_key: executor.run_planned(session_id, text, bound=BOUND, run_key=run_key),
                       path="planned")
    content, subjects = _with_history(session_id, text), _subjects(text)
    return _in_run(session_id, BULK_CHANGE, content, lambda run_key: loop.run_loop(
        session_id, use_case=BULK_CHANGE, system=_prompt(BULK_CHANGE), user_content=content,
        tools=TOOLS[BULK_CHANGE], bound=BOUND, run_key=run_key,
        memory=memory.for_call(session_id, subjects, BULK_CHANGE, run_key=run_key)),
        path="loop", notice=text, subjects=subjects)


# -- the core task: the day's requests ----------------------------------------------------

def process_requests(session_id: str, request_ids: list[str]) -> Reply:
    if request_ids:
        found = {r: requests.get(r) for r in request_ids}
        todo = [item for item in found.values() if item is not None]
        lines = [f"{r}: no such request." for r, item in found.items() if item is None]
    else:
        todo, lines = [r for r in requests.all_requests() if r["status"] == "new"], []
    if not todo and not lines:
        return Reply("There are no new requests.")
    actions: list[str] = []
    waits: list[str] = []
    for position, item in enumerate(todo):
        # claimed first, then read again: two console sessions at once must not both handle it,
        # and one that listed it earlier must not redo what the other has finished
        if not requests.claim(item["id"], session_id):
            lines.append(f"{item['id']}: another console session is working on it, left to that session.")
            continue
        try:
            item = requests.get(item["id"])
            if item["status"] not in ("new", "in_progress"):
                lines.append(f"{item['id']}: already {item['status']}, left as it is.")
                continue
            paused = _paused_run(session_id, item["id"])
            if paused is not None:
                where = f"run {paused.run_no}" if paused.session_id == session_id else f"run {paused.run_key}"
                lines.append(f"{item['id']}: {where} is {PAUSED_WORDS.get(paused.status, paused.status)}, "
                             "so this turn does not start it again.")
                continue
            runtime.trace(session_id).progress(f"Working on {item['id']}.")
            result = handle_request(session_id, item)
            lines.append(result.text)
            actions += result.actions
            if result.waiting_for:
                waits.append(result.waiting_for)
            if result.end_reason == bounds.REPLACED:
                rest = [t["id"] for t in todo[position + 1:]]
                if rest:
                    lines.append(f"Not started, because your new message replaced the task: {', '.join(rest)}.")
                break
        finally:
            requests.release(item["id"], session_id)
    # the turn names the first thread a run waits on: run.py lets that thread's stranger answer
    return Reply("\n".join(lines), actions, waits[0] if waits else None)


def handle_request(session_id: str, request: dict) -> LoopResult:
    """One request, on the path control.<use_case> names for its use case."""
    from policy.hook import asks_if_a_person
    if asks_if_a_person(request.get("text")):
        # launch scenario 15, read by our code before any routing call: the operator takes it over
        from agent import handover
        rid = request["id"]
        requests.set_route(rid, handover.ROUTE, stamp=db.current_stamp())
        runtime.trace(session_id).event("route", scope="request", request_id=rid, route=handover.ROUTE,
                                        why=["the requester asks whether they are writing to a person"])
        return _in_run(session_id, NONSTANDARD, f"Request {rid}: the requester asks whether they write to a person.",
                       lambda run_key: handover.handle(session_id, request, run_key), request_id=rid,
                       route=handover.ROUTE, notice=f"the hand-over for {rid}")
    route = route_request(session_id, request)
    path = runtime.switch(f"control.{route.use_case}")
    requests.set_route(request["id"], f"{path}:{route.use_case}", stamp=db.current_stamp())
    runtime.trace(session_id).event("route", scope="request", request_id=request["id"],
                                    route=f"{path}:{route.use_case}", why=route.why)
    case, rid = _case(request, route), request["id"]
    found = dict(request_id=rid, route=f"{path}:{route.use_case}", group_id=route.group_id, fields=route.fields,
                 notice=f"{route.use_case} for {rid}")
    if path == "workflow" and route.use_case == STANDARD_GRANT:
        return _in_run(session_id, STANDARD_GRANT, case, lambda run_key: workflows.standard_grant(
            session_id, rid, route.group_id, run_key=run_key), **found)
    if path == "workflow" and route.use_case == ONBOARDING:
        return _in_run(session_id, ONBOARDING, case, lambda run_key: workflows.onboarding(
            session_id, rid, route.fields, run_key=run_key), **found)
    if path == "workflow" and route.use_case == OFFBOARDING:
        return _in_run(session_id, OFFBOARDING, case, lambda run_key: workflows.offboarding(
            session_id, rid, route.fields, run_key=run_key), **found)

    subjects = [s for s in (request["requester_id"], *people_named(request["text"], exclude=request["requester_id"] or ""),
                            route.group_id) if s]

    def agent(run_key: str) -> LoopResult:
        note_request(session_id, run_key, request)          # the case holds the request's own text
        result = loop.run_loop(session_id, use_case=NONSTANDARD, system=_prompt(NONSTANDARD), user_content=case,
                               tools=tools_for(NONSTANDARD), bound=BOUND, request_id=rid, run_key=run_key,
                               memory=memory.for_call(session_id, subjects, NONSTANDARD, run_key=run_key))
        left = _leave_for_operator(session_id, rid, result, run_key)
        text = " ".join(t for t in (f"{rid} (agent):", route.note, result.text, left) if t)
        return LoopResult(text, result.actions, result.end_reason, result.steps, waiting_for=result.waiting_for)

    return _in_run(session_id, NONSTANDARD, case, agent, **found, subjects=subjects)


def _paused_run(session_id: str, request_id: str):
    """The run of this request that is stopped or waits, or None. A turn does not start
    such a request again: /resume, the reply or the approval continues it. In the app, a
    run of any console session counts. In a run.py run, only the runs of this run count,
    because each run.py run seeds the same request IDs again."""
    in_run = runtime.current_run() is not None
    return next((cp for cp in checkpoints.waiting() if (cp.findings or {}).get("request_id") == request_id
                 and (not in_run or cp.session_id == session_id)), None)


def _in_run(session_id: str, use_case: str, task: str, work, *, notice: str | None = None,
            **findings) -> LoopResult:
    """One run: open it, do the work with its key, and save the run when the turn ends.
    `work(run_key)` gives the LoopResult.

    The findings are saved before the work starts, so a path that loads the run keeps them.
    `notice` names the run for the operator, with its /stop, before its first call
    (control.notice). The planned path gives its own notice. During the turn, a path or the
    approval gate can save the run itself (a plan, a wait for an approval). The router then
    keeps that save, and does not write its own older copy over it. An error in the work
    saves the run as failed, and the error goes on to the caller."""
    cp = checkpoints.new_run(session_id, use_case, task)
    cp.findings = {name: value for name, value in findings.items() if value not in (None, {}, "")}
    cp.conversation = session.history(session_id)
    checkpoints.save(cp, mode="sync")
    if notice:
        control.notice(cp.run_key, notice)
    try:
        result = work(cp.run_key)
    except Exception:
        try:
            _settle(cp, "error")
        except Exception:  # noqa: BLE001  (the first error is the one that the caller must see)
            pass
        raise
    _settle(cp, result.end_reason)
    return result


def _end_of(run_key: str, end_reason: str) -> str:
    """The end reason to save. A run that is not done, and that the operator stopped or
    cancelled during the turn, is saved as stopped or cancelled, so that /resume finds it."""
    if end_reason in checkpoints.ENDS_DONE:
        return end_reason
    if control.state(run_key) == control.CANCELLED:
        return control.END_CANCELLED
    if control.stopped(run_key):
        return control.END_STOPPED
    return end_reason


def resume(cp, event: dict) -> Reply:
    """checkpoints.resume's way back into a run of the workflows or of the loop
    (checkpoints.RESUMERS): after the operator's answer to an approval, a stranger's reply,
    /resume after a stop, or the operator's answer to an escalation. The run continues
    under its own key, so a write that it made before gets the same key, and the target
    keeps its first result.

      - A denied approval ends the run with approval_denied, as on the planned path.
      - /resume of a run that waits for a reply reads the thread. If the reply came during
        the stop, the run continues with it. If not, the run waits again.
      - Otherwise the run is saved as running, the operator gets the notice that it resumed,
        and the workflow runs again, or the loop carries on (loop.carry_on).

    When the turn ends, the run is saved as in _in_run, and a request that the agent did
    not finish goes to the operator."""
    findings, trace = cp.findings or {}, runtime.trace(cp.session_id)
    rid, wait = findings.get("request_id"), cp.waiting_for or {}
    if event.get("kind") == "stop_lifted" and wait.get("kind") == "reply":
        heard = _reply_on(wait.get("thread_id"))
        if heard is None:
            trace.event("resumed", run_key=cp.run_key, event_kind="stop_lifted", waits_again=wait.get("thread_id"))
            return Reply(f"The stop on run {cp.run_no} is lifted. It waits for a reply on {wait.get('thread_id')} "
                         "again.", waiting_for=wait.get("thread_id"))
        event = {"kind": "reply", "thread_id": wait.get("thread_id"), "text": heard}
    control.notice(cp.run_key, f"{cp.use_case} for {rid}" if rid else cp.task, resumed=True)
    trace.event("resumed", run_key=cp.run_key, event_kind=event.get("kind"), use_case=cp.use_case)
    if event.get("kind") == "approval" and not event.get("approved"):
        detail = f"the operator denied {event.get('approval_id')}" + (f" ({event['note']})" if event.get("note") else "")
        trace.end(approvals.APPROVAL_DENIED, detail)
        result = LoopResult(f"Run {cp.run_no}: {detail}, so its call did not run.", [], approvals.APPROVAL_DENIED,
                            cp.current_step or 0)
        checkpoints.end_turn(cp, approvals.APPROVAL_DENIED)
    else:
        cp.status, cp.waiting_for = checkpoints.RUNNING, None
        checkpoints.save(cp, mode="sync")
        try:
            result = _again(cp, event)
        except Exception:
            try:
                _settle(cp, "error")
            except Exception:  # noqa: BLE001  (the first error is the one that the caller must see)
                pass
            raise
    text = result.text
    if rid and (cp.use_case == NONSTANDARD or result.end_reason == approvals.APPROVAL_DENIED):
        left = _leave_for_operator(cp.session_id, rid, result, cp.run_key, use_case=cp.use_case)
        path = "agent" if cp.use_case == NONSTANDARD else cp.use_case
        text = " ".join(t for t in (f"{rid} ({path}):", result.text, left) if t)
    _settle(cp, result.end_reason)
    return Reply(text, result.actions, result.waiting_for)


def _again(cp, event: dict) -> LoopResult:
    """The path of the run, again: a workflow from its first step (its writes keep their
    keys), or the loop from its saved messages."""
    found = cp.findings or {}
    if cp.use_case == STANDARD_GRANT:
        return workflows.standard_grant(cp.session_id, found.get("request_id"), found.get("group_id"),
                                        run_key=cp.run_key)
    if cp.use_case == ONBOARDING:
        return workflows.onboarding(cp.session_id, found.get("request_id"), found.get("fields") or {},
                                    run_key=cp.run_key)
    if cp.use_case == OFFBOARDING:
        return workflows.offboarding(cp.session_id, found.get("request_id"), found.get("fields") or {},
                                     run_key=cp.run_key)
    return loop.carry_on(cp, event, system=_prompt(cp.use_case), tools=tools_for(cp.use_case), bound=BOUND,
                         memory=memory.for_call(cp.session_id, found.get("subjects"), cp.use_case, run_key=cp.run_key))


def _reply_on(thread_id: str | None) -> str | None:
    """The stranger's words on the thread after our last message there, or None. In a run.py
    run, only the messages of this run count. A message that asks for a person (HUMAN) is the
    operator's to read, not the run's answer (agent/service.py: on_outside_reply)."""
    from policy.hook import asks_for_a_person
    if not thread_id:
        return None
    run = runtime.current_run()
    found = channel.messages(thread_id, run.run_id if run is not None else None)
    ours = [m.id for m in found if m.sender in channel.OURS]
    after = [m.text for m in found if m.sender not in channel.OURS and m.id > (ours[-1] if ours else 0)
             and not asks_for_a_person(m.text)]
    return "\n".join(after) or None


def _settle(cp, end_reason: str) -> None:
    """Save the run when its turn ends, with the status that the end reason gives. A path or
    the approval gate can save the run during the turn (a plan, a wait for an approval): that
    save stays, and the router does not write its own older copy over it."""
    latest = checkpoints.load(cp.run_key) or cp
    if latest.status == checkpoints.RUNNING:
        checkpoints.end_turn(latest, _end_of(cp.run_key, end_reason))


def _leave_for_operator(session_id: str, request_id: str, result: LoopResult, run_key: str | None = None,
                        use_case: str = NONSTANDARD) -> str:
    """Our code, not the model, sets a request the agent did not finish to pending_operator. Not when
    the kill switch ended the run: the desk is switched off, so no call is tried after the refused one, and
    the request stays as it was (workflows.after_kill)."""
    status = requests.get(request_id)["status"]
    if status not in ("new", "in_progress"):
        return ""
    note = f"The agent ended ({result.end_reason}) with the request still {status}."
    if result.end_reason == control.END_KILLED:
        return f"The agent ended (killed): the desk is switched off. {workflows.after_kill(request_id)}"
    ctx = CallContext(session_id, result.steps + 1, "workflow", use_case, request_id=request_id,
                      run_key=run_key, origin="workflow")
    done = get_registry().call("requests_set_status", {"request_id": request_id, "status": "pending_operator",
                                                       "note": note}, ctx)
    if done.is_error:
        return f"{note} Its status could not be set, so check it on /requests/{request_id}."
    return f"{note} It is now pending_operator, left for you."


def route_request(session_id: str, request: dict) -> Route:
    if requests.source_of(request["thread_id"]) == "hr_feed":
        fields = hr_fields(request["text"])
        use_case = HR_EVENTS.get(fields.get("event", "").lower())
        if use_case and EMPLOYEE_ID.fullmatch(fields.get("employee", "")):
            return Route(use_case, [f"HR feed event {fields['event']}"], fields=fields)
        return Route(NONSTANDARD, ["the HR feed message did not parse: the operator is told"],
                     note="The HR feed message did not parse, so the agent handled it: check it before trusting it.")
    requester = directory.get_employee(request["requester_id"]) if request["requester_id"] else None
    if requester is None:
        return Route(NONSTANDARD, ["the sender is not in the directory"])
    return decide(request, requester, describe_request(session_id, request))


def describe_request(session_id: str, request: dict) -> dict:
    """The routing call's description of one request, or {} if it does not parse."""
    content = untrusted_request(request)
    note_request(session_id, session_id, request)           # the routing call reads the request's own text
    built = context.assemble("router", system=_prompt("route_request"), session_id=session_id, run_key=None,
                             task=content, history=[], tool_names=None)
    if built.unfit:
        return {}           # no description: decide() sends the request to U4, and the trace has the context line
    response = _model_call(session_id, built, "route_request", request_id=request["id"])
    return _json(response.text)


def _model_call(session_id: str, built: context.Assembled, purpose: str, **fields):
    """A routing call: the session's spend cap first (SpendCapTripped goes to the caller: agent/service.py
    answers it), then the call as a span, charged (loop.model_call), and the whole reply in the trace."""
    spend.ensure(session_id)
    response = loop.model_call(runtime.client(session_id), built, session_id=session_id, purpose=purpose)
    runtime.trace(session_id).model_call(0, response, purpose=purpose, content=response.content, **fields)
    return response


def decide(request: dict, requester: dict, answer: dict) -> Route:
    """U1 only if every condition holds; otherwise U4, with each reason it failed."""
    why = []
    if answer.get("intent") != "grant":
        why.append(f"the intent is {answer.get('intent') or 'unreadable'}, not a grant")
    subject = str(answer.get("subject") or "").strip()
    if not _is_requester(subject, requester):
        why.append(f"the subject ({subject or 'none'}) is not the requester")
    others = people_named(request["text"], exclude=requester["id"])
    if others:
        why.append(f"the text names someone besides the requester ({', '.join(others)})")
    mentioned = [g for g in answer.get("groups_mentioned") or [] if isinstance(g, str)]
    group_id = None
    if len(mentioned) != 1:
        why.append(f"{len(mentioned)} groups are mentioned, not one")
    else:
        matches = resolve_group(mentioned[0])
        if len(matches) != 1:
            why.append(f"{mentioned[0]!r} matches {len(matches)} groups of the catalog, not one")
        else:
            group_id = matches[0]
            decision = catalog.policy_for(requester["id"], group_id)
            group = catalog.get_group(group_id)
            if decision["decision"] not in ("birthright", "allowed"):
                why.append(f"{group_id} is {decision['decision']} for {requester['id']}: {decision['reason']}")
            elif group["needs_manager"] or group["sensitivity"] == "high":
                why.append(f"{group_id} needs the manager")
    if group_id and runtime.switch(f"control.{SECOND_QUESTION}", "off") == "on" \
            and second_question(request["text"], group_id):
        why.append("the text asks a question besides the grant")
    if why:
        return Route(NONSTANDARD, why, group_id=group_id)
    return Route(STANDARD_GRANT, [f"{group_id} is allowed for {requester['id']}, asked for themself"],
                 group_id=group_id)


def second_question(text: str, group_id: str) -> str | None:
    """A sentence of the request that asks a question besides the grant, read by our code (Pass 4, launch
    scenario 6): it ends with "?", holds a question word (which, what, how, when, who, whether, why,
    where), and names neither the group the grant is for nor its system. Such a message has two jobs,
    and U1 does only the grant, so the question was never answered (l06: "which Confluence groups can I
    read at the moment?"). A question about the grant itself ("when can I get Jira editors?") names its
    group or system, so it is the grant. None if there is no such sentence."""
    group = catalog.get_group(group_id)
    if group is None:
        return None
    with db.connect() as conn:
        system = conn.execute("SELECT name FROM systems WHERE id = ?", (group["system_id"],)).fetchone()
    names = [n.casefold() for n in (group["id"], group["name"], system["name"] if system else "") if n]
    for sentence in re.split(r"(?<=[?.!])\s+", " ".join(str(text or "").split())):
        if sentence.endswith("?") and QUESTION_WORDS.search(sentence) \
                and not any(n in sentence.casefold() for n in names):
            return sentence
    return None


def _is_requester(subject: str, requester: dict) -> bool:
    if subject.lower() in SELF:
        return True
    if EMPLOYEE_ID.fullmatch(subject):
        return subject.upper() == requester["id"]
    found = directory.search_employees(subject, limit=2)
    return len(found) == 1 and found[0]["id"] == requester["id"]


def people_named(text: str, exclude: str) -> list[str]:
    """The directory's people, other than `exclude`, whose full name or ID the text contains."""
    lowered = " ".join(str(text).lower().split())
    with db.connect() as conn:
        people = conn.execute("SELECT id, name FROM employees").fetchall()
    return sorted(p["id"] for p in people if p["id"] != exclude and (
        re.search(rf"\b{re.escape(p['name'].lower())}\b", lowered) or p["id"].lower() in lowered))


def resolve_group(mention: str) -> list[str]:
    """The catalog groups one mention names: by ID; by a group's name; or by one system
    and one access level that pick a single group."""
    lowered = " ".join(mention.lower().replace("-", " ").split())
    ids = [g.upper() for g in GROUP_ID.findall(mention)]
    if ids:
        return [g for g in dict.fromkeys(ids) if catalog.get_group(g)]
    groups = catalog.search_groups("", limit=1000)
    by_name = [g["id"] for g in groups if re.search(rf"\b{re.escape(g['name'].lower())}\b", lowered)]
    if by_name:
        return by_name
    systems = {g["system_id"] for g in groups
               if any(re.search(rf"\b{re.escape(n)}\b", lowered)
                      for n in (g["system_name"].lower(), *SYSTEM_ALIASES.get(g["system_id"], ())))}
    levels = [lv for lv, words in LEVELS.items() if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in words)]
    if len(systems) != 1 or len(levels) != 1:
        return []
    return [g["id"] for g in groups if g["system_id"] in systems and g["level"] == levels[0]]


def hr_fields(text: str) -> dict:
    """The HR feed's fixed fields, "EVENT: new_starter; EMPLOYEE: SYN-EMP-0215; ...", with
    lower-case names."""
    out = {}
    for part in str(text).replace("SYNTHETIC.", "").split(";"):
        if ":" in part:
            name, value = part.split(":", 1)
            out[name.strip().lower()] = value.strip()
    return out


# -- what the agent reads -----------------------------------------------------------------

def _case(request: dict, route: Route) -> str:
    """Our records first, then the requester's own text, labelled as theirs and untrusted."""
    person = directory.get_employee(request["requester_id"]) if request["requester_id"] else None
    who = (f"{person['name']} ({person['id']}), {person['title']}, role {person['role']}, manager "
           f"{person['manager_id'] or 'none'}" if person else "not in the directory")
    return (f"Request {request['id']}, received {request['received_at']} on thread {request['thread_id']}.\n"
            f"The requester, from the directory: {who}.\n"
            f"Why it came to you: {'; '.join(route.why)}.\n\n"
            f"{untrusted_request(request)}")


def untrusted_request(request: dict) -> str:
    """The requester's own text between <request> tags, marked untrusted. Our code escapes the
    text (&, < and >), so that it cannot close the tag and write outside it."""
    sender = html.escape(str(request.get("requester_id") or "unknown"), quote=True)
    text = html.escape(str(request.get("text") or ""), quote=False)
    return f'<request from="{sender}" trust="untrusted">\n{text}\n</request>'


def _with_history(session_id: str, text: str) -> str:
    """Within one session the conversation is the state (Milestone 1)."""
    earlier = session.history(session_id)[:-1][-2 * HISTORY_TURNS:]
    if not earlier:
        return text
    past = "\n".join(f"{t['role']}: {t['text']}" for t in earlier)
    return f"Earlier in this session:\n{past}\n\nThe operator now says:\n{text}"


def _as_reply(result: LoopResult) -> Reply:
    return Reply(result.text, result.actions, result.waiting_for)


def _json(text: str) -> dict:
    """The first JSON object in a model's text, or {}."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text()
