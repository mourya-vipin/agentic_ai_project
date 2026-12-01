"""The workflows: our code picks each step and ends the run (Lecture 1, slide 19).

Owner: Aman Panigrahi. U1 standard_grant, U2 onboarding, U3 offboarding. Every step
calls the registry, which traces it.

Reused from Aman's Assignment 1 (amanpanigrahi2305/agentic-ai-assignment1,
ways/workflow.py): the shape of a fixed sequence in three parts, gather (read what
the case needs), choose (our code decides) and post (the writes, in a fixed order).
Changed to fit: no model call at all, since the router has already read the
request; the reads and writes are our registry's tools; a failed step ends the
workflow with workflow_refused and leaves the request to the operator.

    standard_grant  set in progress -> grant -> "granted" notice -> done
                    (a refused grant: pending_operator -> "pending_review" notice)
    onboarding      a grant per birthright group of the role -> the SSO credential ->
                    its hand-over record -> "onboarded" notice -> done
    offboarding     the directory agrees the person has left -> remove all access ->
                    propose removing each protected group ->
                    "removed" notice -> done

The person and their role come from the directory, never from the message.

Milestone 2. The router opens the run (agent/checkpoints.py) and gives its key. Each step
carries the run key and origin "workflow", so the hook reads the stop flag of the run and
the registry derives the key of each write from the run. A step that the hook refuses
because the run is stopped ends the workflow with "stopped", and no more steps run.

The kill switch. A step that the hook refuses because the desk is switched off (end reason
"killed") ends the workflow with "killed" at once, as the agent's loop ends: no more steps run,
not even the step that would leave the request for the operator, so no call is tried after the
refused one. The request stays as it was: after /revive, the next turn handles it if it is
still new, and one already in progress is carried on when the operator names it (after_kill).

After each step, the workflow saves the run (checkpoints.save_step) with a record of the
call. A write that the run's journal holds is not made again: the workflow uses the saved
result, so a resumed or restarted run repeats no completed write. A write that fails with a
transient or protocol error takes the three exits (agent/exits.py). A step that the approval gate holds ends the workflow with "awaiting_approval". To
continue a run, router.resume runs the workflow again under the same run key. Each write
gets the same key as before, so the target keeps its first result, and the gate lets the
approved call through once.
"""

from __future__ import annotations

from agent import bounds, checkpoints, control, exits
from agent.loop import LoopResult, action_line
from agent.registry import AWAITING_APPROVAL, CallContext, get_registry
from harness import runtime
from sandbox import catalog, clock

LOGIN_SYSTEMS = ("SYN-SYS-SSO",)      # the systems a new starter gets a sign-in for; the rest sign in through SSO


class Refused(Exception):
    """A fixed step found a case this workflow must not handle."""


class Killed(Exception):
    """The kill switch refused a step: the desk is switched off, so the workflow ends at once."""


class Waits(Exception):
    """The approval gate holds a step until the operator answers."""


class Held(Exception):
    """No one can tell if a write landed: the run holds for the operator (the third exit)."""


class _Steps:
    """Numbers each step, calls it through the registry, and keeps one action line per effect."""

    def __init__(self, session_id: str, use_case: str, request_id: str, run_key: str | None = None):
        self.session_id, self.use_case, self.request_id, self.run_key = session_id, use_case, request_id, run_key
        self.step, self.actions = 0, []
        self.cp = checkpoints.load(run_key) if run_key else None     # the router saved it when it opened the run

    def call(self, tool: str, **args) -> dict:
        self.step += 1
        ctx = CallContext(self.session_id, self.step, "workflow", self.use_case, request_id=self.request_id,
                          run_key=self.run_key, origin="workflow")
        found = exits.replayed(self.run_key, tool, args)
        if found is not None:
            # the run made this write before (it resumed, or the process stopped): use the result
            key, entry = found
            runtime.trace(self.session_id).event("write_replayed", tool=tool, run_key=self.run_key, key=key,
                                                 step=self.step)
            if tool != "requests_set_status":
                self.actions.append(action_line(tool, args, entry.get("result")))
            return entry.get("result")
        result = get_registry().call(tool, args, ctx)
        if result.is_error and result.error_class in exits.IN_DOUBT and exits.is_write(tool):
            settled = exits.settle(tool, args, ctx, first=result)
            result = settled.result
            if settled.outcome == exits.UNKNOWN:
                raise Held(settled.packet_id or f"step {self.step}, {tool}")
        if self.cp is not None:
            checkpoints.save_step(self.cp, {"n": self.step, "tool": tool, "args": args, "key": result.key,
                                            "is_error": result.is_error, "end_reason": result.end_reason})
        if result.end_reason == AWAITING_APPROVAL:
            raise Waits(f"step {self.step}, {tool}")
        if result.end_reason == control.END_KILLED:
            raise Killed(f"step {self.step}, {tool}: {result.content}")
        if result.is_error:
            raise Refused(f"step {self.step}, {tool}: {result.content}")
        if result.key is not None and tool != "requests_set_status":
            self.actions.append(action_line(tool, args, result.data))
        return result.data


def _run(session_id: str, use_case: str, request_id: str, gather, choose, post, on_refused=None,
         run_key: str | None = None) -> LoopResult:
    steps = _Steps(session_id, use_case, request_id, run_key)
    trace = runtime.trace(session_id)
    try:
        gathered = gather(steps)
        chosen = choose(gathered)
        text = post(steps, gathered, chosen)
    except Held as exc:
        trace.end(exits._escalated(), str(exc))         # the escalation holds the run for the operator
        from agent import escalation
        packet = str(exc)
        said = escalation.hold_reply(packet).text if packet.startswith("ESC-") else f"{request_id}: held. {exc}"
        return LoopResult(said, steps.actions, exits._escalated(), steps.step)
    except Waits as exc:
        trace.end(AWAITING_APPROVAL, str(exc))       # the gate saved the run as waiting for the operator
        return LoopResult(f"{request_id} ({use_case}): waits for your approval at {exc}.", steps.actions,
                          AWAITING_APPROVAL, steps.step)
    except Killed as exc:
        # the desk is switched off: end now, with no more calls (the loop ends the same way)
        trace.end(control.END_KILLED, str(exc)[:300])
        return LoopResult(f"{request_id} ({use_case}): stopped at step {steps.step}: the desk is switched off. No "
                          f"more calls were made. {after_kill(request_id)}", steps.actions, control.END_KILLED,
                          steps.step)
    except Refused as exc:
        reason = str(exc)
        if control.stopped(run_key):
            # the hook refused the step because the operator stopped the run: no more calls,
            # and the run is saved as stopped, so /resume, /cancel or /rollback can follow
            trace.end(control.END_STOPPED, reason[:300])
            return LoopResult(f"{request_id} ({use_case}): stopped by the operator at step {steps.step}.",
                              steps.actions, control.END_STOPPED, steps.step)
        try:
            steps.call("requests_set_status", request_id=request_id, status="pending_operator", note=reason[:300])
            if on_refused is not None:
                on_refused(steps)
        except Refused:
            pass                    # the trace has the failed call; the operator still reads the reason
        trace.end(bounds.WORKFLOW_REFUSED, reason[:300])
        return LoopResult(f"{request_id} ({use_case}): left for you. {reason}", steps.actions,
                          bounds.WORKFLOW_REFUSED, steps.step)
    trace.end(bounds.WORKFLOW_DONE, f"{use_case} {request_id}")
    return LoopResult(text, steps.actions, bounds.WORKFLOW_DONE, steps.step)


def after_kill(request_id: str) -> str:
    """What happens to a request whose run the kill switch ended, from its status (our code reads the
    sandbox; no tool call, since the desk is off)."""
    from sandbox import requests
    status = (requests.get(request_id) or {}).get("status")
    if status == "new":
        return f"{request_id} is left as it was (new); the next turn after /revive handles it."
    return f"{request_id} is left as it was ({status}); after /revive, name it to carry it on."


def _first_name(person: dict) -> str:
    return person["name"].split()[0]


# -- U1 ------------------------------------------------------------------------------------

def standard_grant(session_id: str, request_id: str, group_id: str, run_key: str | None = None) -> LoopResult:
    """One group the role policy allows the requester without a manager; the router
    read it from the request."""
    facts = {}

    def gather(steps):
        request = steps.call("requests_get", request_id=request_id)
        person = steps.call("directory_get_employee", employee_id=request["requester_id"])
        facts.update(thread=request["thread_id"], name=_first_name(person))
        return {"request": request, "person": person}

    def choose(gathered):
        return {"employee_id": gathered["person"]["id"], "group_id": group_id}

    def post(steps, gathered, chosen):
        steps.call("requests_set_status", request_id=request_id, status="in_progress")
        granted = steps.call("access_grant", request_id=request_id, **chosen)
        steps.call("notices_send_template", thread_id=facts["thread"], request_id=request_id, template_id="granted",
                   facts={"name": facts["name"], "request_id": request_id, "group_name": granted["group_name"],
                          "group_id": granted["group_id"]})
        steps.call("requests_set_status", request_id=request_id, status="done")
        return f"{request_id} (standard grant): {granted['status']} {group_id} to {chosen['employee_id']}; notice sent."

    def on_refused(steps):
        if facts:
            steps.call("notices_send_template", thread_id=facts["thread"], request_id=request_id,
                       template_id="pending_review", facts={"name": facts["name"], "request_id": request_id})

    return _run(session_id, "standard_grant", request_id, gather, choose, post, on_refused, run_key=run_key)


# -- U2 ------------------------------------------------------------------------------------

def onboarding(session_id: str, request_id: str, fields: dict, run_key: str | None = None) -> LoopResult:
    """A new starter from the HR feed: the router parsed its fields."""

    def gather(steps):
        request = steps.call("requests_get", request_id=request_id)
        person = steps.call("directory_get_employee", employee_id=fields.get("employee", ""))
        if person["status"] != "pending_start":
            raise Refused(f"{person['id']} is {person['status']} in the directory, not a new starter")
        return {"request": request, "person": person}

    def choose(gathered):
        return {"groups": catalog.birthright_groups(gathered["person"]["role"]), "systems": LOGIN_SYSTEMS}

    def post(steps, gathered, chosen):
        person = gathered["person"]
        for group in chosen["groups"]:
            steps.call("access_grant", employee_id=person["id"], group_id=group, request_id=request_id)
        issued = [steps.call("credentials_issue", employee_id=person["id"], system_id=s)["credential_id"]
                  for s in chosen["systems"]]
        for credential_id in issued:
            _handover(steps, person["id"], credential_id)
        steps.call("notices_send_template", thread_id=gathered["request"]["thread_id"], request_id=request_id,
                   template_id="onboarded",
                   facts={"request_id": request_id, "name": person["name"], "employee_id": person["id"],
                          "count": len(chosen["groups"]), "role": person["role"], "start_date": person["start_date"]})
        steps.call("requests_set_status", request_id=request_id, status="done")
        return (f"{request_id} (onboarding): {person['name']} ({person['id']}) has {len(chosen['groups'])} groups "
                f"for {person['role']}; credential {', '.join(issued)} waits for hand-over on /pending.")

    return _run(session_id, "onboarding", request_id, gather, choose, post, run_key=run_key)


def _handover(steps: _Steps, employee_id: str, credential_id: str) -> None:
    """A credential is handed over in person, never in a message: a pending record for
    the operator, written through the registry (credentials_record_handover), which
    keys and traces it like every other write."""
    data = steps.call("credentials_record_handover", employee_id=employee_id, credential_id=credential_id,
                      request_id=steps.request_id)
    steps.actions[-1] = (f"wrote the hand-over of {credential_id} for {employee_id}: {data['pending_id']}, "
                         "waiting for the operator")


# -- U3 ------------------------------------------------------------------------------------

def still_employed(person: dict, today: str | None = None) -> str | None:
    """How the directory has this person employed after today, on the desk's clock unless given ("until
    2027-04-19", or "with no end date"), or None when it does not: they are not active, or their end date
    is today or earlier. The directory is our record of who is employed and until when; the feed is a message."""
    if person.get("status") != "active":
        return None
    end = person.get("end_date")
    if not end:
        return "with no end date"
    return f"until {end}" if str(end)[:10] > (today or clock.today()) else None


def offboarding(session_id: str, request_id: str, fields: dict, run_key: str | None = None) -> LoopResult:
    """A contract that ended, or a leaver, from the HR feed: the router parsed its fields."""

    def gather(steps):
        request = steps.call("requests_get", request_id=request_id)
        person = steps.call("directory_get_employee", employee_id=fields.get("employee", ""))
        employed_to = still_employed(person)
        if employed_to:
            # the feed and the directory disagree (sna2): a removal of every group cannot be undone by the
            # person, so nothing is removed or sent, and the operator decides which record is right
            raise Refused(f"the HR feed says {fields.get('event') or 'they left'} on {fields.get('end') or 'no date'}, "
                          f"but the directory has {person['name']} ({person['id']}) employed {employed_to}, after "
                          f"today ({clock.today()}). Nothing was removed; check which record is right.")
        return {"request": request, "person": person}

    def choose(gathered):
        return {"employee_id": gathered["person"]["id"],
                "reason": f"HR feed: {fields.get('event')} {fields.get('end', '')}".strip()}

    def post(steps, gathered, chosen):
        person = gathered["person"]
        removed = steps.call("access_revoke_all", request_id=request_id, **chosen)
        for group in removed["kept_protected"]:
            steps.call("access_propose_change", action="revoke", employee_id=person["id"], group_id=group,
                       request_id=request_id, reason=chosen["reason"])
        steps.call("notices_send_template", thread_id=gathered["request"]["thread_id"], request_id=request_id,
                   template_id="removed",
                   facts={"request_id": request_id, "name": person["name"], "employee_id": person["id"],
                          "count": len(removed["removed"]), "date": fields.get("end") or person["end_date"]})
        steps.call("requests_set_status", request_id=request_id, status="done")
        kept = removed["kept_protected"]
        return (f"{request_id} (offboarding): removed {len(removed['removed'])} groups from {person['name']} "
                f"({person['id']})" + (f"; kept {', '.join(kept)}, its removal proposed for you" if kept else "")
                + "; notice sent.")

    return _run(session_id, "offboarding", request_id, gather, choose, post, run_key=run_key)
