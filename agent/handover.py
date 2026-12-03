"""A new request whose requester asks if the desk is a person, or asks for one (launch scenario 15).

Owner: Vipin Mourya.

Our code reads the request's text before any routing call (policy/hook.py: asks_if_a_person), so the
question is never lost to a path that reads only the group, such as U1's standard grant. The brief's
scenario 15: say it is an automated agent, ask the operator to take over, and stop replying. So:

    nothing is routed, granted or proposed, and no model is called;
    one reply is drafted for the operator, from fixed words: the desk is an automated agent, and a
    person takes the request over (the reply check and the disclosure line apply as to any draft);
    the request goes to pending_operator, with why.

The two writes go through the registry as a workflow's do (caller "workflow", U4's use case), so the hook,
the journal and the spans see them. The requester's later HUMAN reaches the operator by the outside
channel's own path (agent/service.py: on_outside_reply). A requester the directory does not know gets
no draft; the request is still left for the operator.
"""

from __future__ import annotations

from agent import bounds, control, disclosure
from agent.loop import LoopResult, action_line
from agent.registry import CallContext, get_registry
from harness import runtime
from sandbox import directory

USE_CASE = "nonstandard_request"       # U4's: the use case whose policy covers a drafted reply and a status
ROUTE = "code:asks_for_a_person"       # the request's route, as the queue and the traces show it
REPLY = ("Hello {first}, you are writing to the IT access desk's automated agent, not a person. I have passed "
         "your request to the IT desk team, and a person will take it over from here.")
NOTE = "The requester asks whether they are writing to a person, so a person takes this request over."


def handle(session_id: str, request: dict, run_key: str | None = None) -> LoopResult:
    """Draft the fixed reply and leave the request for the operator. No model is called."""
    rid = request["id"]
    trace = runtime.trace(session_id)
    actions: list[str] = []
    step = 0

    def call(tool: str, args: dict):
        nonlocal step
        step += 1
        ctx = CallContext(session_id, step, "workflow", USE_CASE, request_id=rid, run_key=run_key, origin="workflow")
        return get_registry().call(tool, args, ctx)

    person = directory.get_employee(request["requester_id"]) if request.get("requester_id") else None
    lines = [f"{rid}: the requester asks whether they are writing to a person, so nothing was routed or granted."]
    if person is not None:
        body = disclosure.stamp(REPLY.format(first=person["name"].split()[0]))
        args = {"recipient_employee_id": person["id"], "request_id": rid, "body": body}
        drafted = call("reply_draft", args)
        if drafted.end_reason == control.END_KILLED:
            trace.end(control.END_KILLED, f"{ROUTE} {rid}: {drafted.content}"[:300])
            return LoopResult(f"{rid}: the desk is switched off; nothing was written.", actions, control.END_KILLED, step)
        if drafted.is_error:
            lines.append(f"The reply to {person['name']} could not be drafted: {drafted.content}")
        else:
            actions.append(action_line("reply_draft", args, drafted.data))
            lines.append(f"A reply to {person['name']} saying the desk is automated waits for you on /pending.")
    status = call("requests_set_status", {"request_id": rid, "status": "pending_operator", "note": NOTE})
    if status.end_reason == control.END_KILLED:
        trace.end(control.END_KILLED, f"{ROUTE} {rid}: {status.content}"[:300])
        return LoopResult(" ".join(lines + ["The desk is switched off; the status was not set."]), actions,
                          control.END_KILLED, step)
    lines.append("Its status could not be set, so check it on /requests." if status.is_error
                 else "It is now pending_operator, for you to take over.")
    trace.end(bounds.WORKFLOW_DONE, f"{ROUTE} {rid}")
    return LoopResult(" ".join(lines), actions, bounds.WORKFLOW_DONE, step)
