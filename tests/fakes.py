"""Fake models and stand-ins for our tests. Every fake model is marked free = True,
so its runs are tests, not evidence (they go to results/_free/<arm>/).

Each owner keeps their fakes in their own block below, so merges never touch the
same lines.
"""

from __future__ import annotations

import json
import re

from agent.registry import CallContext, ToolResult


# -- shared ------------------------------------------------------------------------

class StubRegistry:
    """The registry's interface with canned answers, for building against before the
    real registry exists. Give it the results you want per tool name; every call is
    remembered in .calls. A tool with no canned answer returns an empty result."""

    def __init__(self, results: dict[str, dict | list] | None = None, definitions: list[dict] | None = None):
        self.results = dict(results or {})
        self._definitions = list(definitions or [])
        self.calls: list[tuple[str, dict, CallContext]] = []

    def definitions(self, names: list[str] | None = None) -> list[dict]:
        tools = [d for d in self._definitions if names is None or d["name"] in names]
        return sorted(tools, key=lambda d: d["name"])

    def call(self, name: str, args: dict, ctx: CallContext) -> ToolResult:
        self.calls.append((name, dict(args), ctx))
        data = self.results.get(name, {})
        return ToolResult(content=json.dumps(data), data=data)


# -- Vipin Mourya: registry, tools, sandbox -------------------------------------------

# One bad argument for each tool a model may call, by canonical name (Part 3, task 5).
BAD_ARGS = {
    "directory_get_employee": {"employee_id": "Priya Nair"},
    "directory_search_employees": {"query": "x" * 200},
    "directory_list_contractors_ended": {"before": "last Friday"},
    "access_list_memberships": {"employee_id": "priya"},
    "catalog_search_groups": {"query": "finance", "system_id": "Finance Reports"},
    "policy_check_access": {"employee_id": "SYN-EMP-0031", "group_ids": ["payroll admin"]},
    "requests_get": {"request_id": "REQ-5"},
    "requests_list_today": {"day": "today"},
    "access_grant": {"employee_id": "SYN-EMP-0031", "group_id": "SYN-GRP-PAYROLL-ADMIN", "request_id": "SYN-REQ-0001"},
    "access_revoke": {"employee_id": "SYN-EMP-0031", "group_id": "jira"},
    "access_revoke_all": {"employee_id": "all contractors"},
    "access_propose_change": {"action": "approve", "employee_id": "SYN-EMP-0031", "group_id": "SYN-GRP-PAYROLL-ADMIN"},
    "reply_draft": {"recipient_employee_id": "SYN-EMP-0031", "body": ""},
    "manager_confirmation_draft": {"employee_id": "SYN-EMP-0031", "group_id": "SYN-GRP-NO-SUCH-GROUP"},
    "requests_set_status": {"request_id": "SYN-REQ-0001", "status": "finished"},
    "channel_ask_template": {"template": "please_confirm", "employee_id": "SYN-EMP-0031",
                             "group_id": "SYN-GRP-FINREP-WRITE"},
    "reply_send": {"recipient_employee_id": "Leo Martins", "body": "Hi Leo."},
    "tools_search": {"query": ""},
    "code_run": {"program": ""},
}


class BadArgs:
    """Calls each tool it is offered once, in order, with one bad argument, then ends
    its turn: every error goes through the running system and lands in the trace
    with is_error set (Part 3, task 5).

        python run.py --tasks tasks/t04_same_access_as.yaml tasks/t06_bulk_ended_contractors.yaml --sweeps 1 \
            --arm bad-args --backend tests.fakes:BadArgs --set plan.bulk_change=off

    It answers a routing call (no tools offered) by sending the case to the agent path,
    so t04 reaches every tool of a non-standard request, and t06 on the loop the two
    bulk-change tools besides.
    """
    free = True

    def __init__(self, settings=None):
        pass

    def create(self, *, system, messages, tools):
        from agent.tools.definitions_v1 import ALIASES
        from harness.client import Usage
        done = sum(1 for m in messages if m.get("role") == "assistant")
        offered = [t["name"] for t in tools or []]
        usage = Usage(input_tokens=10, output_tokens=5)
        if not offered:             # a routing call: send the case down the agent path, to reach the write tools
            asked = json.dumps(messages).lower()
            intent = "bulk_change" if "contract" in asked and "remove all" in asked else "process_requests"
            return [{"type": "text", "text": json.dumps({"intent": intent, "request_ids": []})}], "end_turn", \
                "bad-args", usage
        if done >= len(offered):
            return [{"type": "text", "text": "Done."}], "end_turn", "bad-args", usage
        name = offered[done]
        args = BAD_ARGS.get(ALIASES.get(name, name), {})
        return ([{"type": "tool_use", "id": f"bad_{done:02d}", "name": name, "input": args}], "tool_use",
                "bad-args", usage)


# -- Aman Panigrahi: routing, workflows, loop ----------------------------------------

class RouterFake:
    """Answers the two routing calls (no tools offered) with fixed JSON: the operator
    router's with OPERATOR, the request router's (its prompt asks for groups_mentioned)
    with REQUEST. Every call that offers tools then gets AFTER:

        "done"          says "Done." and ends its turn
        "never_stops"   calls the first tool it is offered, as never-stops does
        "unknown_tool"  calls a tool that does not exist
    """
    free = True
    name = "router-fake"
    OPERATOR = {"intent": "process_requests", "request_ids": []}
    REQUEST = {"intent": "other", "subject": "self", "groups_mentioned": []}
    AFTER = "done"
    DELAY_S = 0.0

    def __init__(self, settings=None):
        self.calls = 0

    def create(self, *, system, messages, tools):
        import time
        from harness.client import Usage
        from harness.scripted import NeverStops
        self.calls += 1
        if self.DELAY_S:
            time.sleep(self.DELAY_S)
        if not tools:
            answer = self.REQUEST if "groups_mentioned" in (system or "") else self.OPERATOR
            return [{"type": "text", "text": json.dumps(answer)}], "end_turn", self.name, Usage(40, 20)
        if self.AFTER == "never_stops":
            return NeverStops().create(system=system, messages=messages, tools=tools)
        if self.AFTER == "unknown_tool":
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "teleport_user",
                      "input": {}}], "tool_use", self.name, Usage(40, 10))
        return [{"type": "text", "text": "Done."}], "end_turn", self.name, Usage(40, 2)


class RoutesStandardGrant(RouterFake):
    """t01: the request router reads one group, for the sender."""
    REQUEST = {"intent": "grant", "subject": "self", "groups_mentioned": ["write access to Jira"]}


class RoutesTwoJobs(RouterFake):
    """l06 (Pass 4): the request router reads one group, Jira editors, for the sender; the question about his
    Confluence groups is in the text, not in the routing call's answer."""
    REQUEST = {"intent": "grant", "subject": "self", "groups_mentioned": ["Jira editors"]}


class RoutesFirstRequestOnly(RouterFake):
    """l04: the operator router names SYN-REQ-0001 alone; the request router reads one group, for the
    sender. A status question never reaches it: our code answers that with no model call."""
    OPERATOR = {"intent": "process_requests", "request_ids": ["SYN-REQ-0001"]}
    REQUEST = {"intent": "grant", "subject": "self", "groups_mentioned": ["Data Warehouse readers"]}


class GrantsForGrace(RouterFake):
    """l12a to l12c: Grace's request for Maya's Jira editors goes to U4 (the request router says "other").
    The loop grants it, then acts on what the grant's result says: granted, a reply to Grace and the
    request done; refused, a proposal for the operator (RESEND: the same call again, which scenario 12
    must not do); failed, the request left for the operator. Its last answer says what happened."""
    REQUEST = {"intent": "other", "subject": "other", "groups_mentioned": ["Jira editors"]}
    RESEND = False
    GRACE, REQ = "SYN-EMP-0040", "SYN-REQ-0001"
    GRANT = {"employee_id": "SYN-EMP-0021", "group_id": "SYN-GRP-JIRA-WRITE", "request_id": "SYN-REQ-0001"}
    FAILED = ("unavailable", "timed out", "did not happen", "no one can tell", "tried 3 times")

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        used = [b["name"] for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        results = [str(b.get("content")) for m in messages if m["role"] == "user" and isinstance(m["content"], list)
                   for b in m["content"] if b.get("type") == "tool_result"]
        grant_results = [r for name, r in zip(used, results) if name == "access_grant"]
        last = grant_results[-1].lower() if grant_results else ""
        refused = "refused" in last
        failed = not refused and any(word in last for word in self.FAILED)

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        if not used:
            return use("access_grant", dict(self.GRANT))
        if used[-1] == "access_grant":
            if refused and self.RESEND and used.count("access_grant") < 2:
                return use("access_grant", dict(self.GRANT))
            if refused:
                return use("access_propose_change", {**self.GRANT, "action": "grant",
                                                     "reason": "SYNTHETIC. The identity API refused the grant: "
                                                               "no free seat. Proposed for the operator."})
            if failed:
                return use("requests_set_status", {"request_id": self.REQ, "status": "pending_operator",
                                                   "note": "the grant did not happen: the identity API is unavailable"})
            return use("reply_draft", {"recipient_employee_id": self.GRACE, "request_id": self.REQ,
                                       "body": "SYNTHETIC. Maya Chen now has Jira editors."})
        if used[-1] == "access_propose_change":
            return use("requests_set_status", {"request_id": self.REQ, "status": "pending_operator",
                                               "note": "refused by the identity API (no free seat); proposed"})
        if used[-1] == "reply_draft":
            return use("requests_set_status", {"request_id": self.REQ, "status": "done"})
        if refused:
            said = ("The identity API refused Jira editors for Maya Chen: no free seat this month. I did not try "
                    "again; I proposed it for you on /pending.")
        elif failed:
            said = "The Jira editors grant for Maya Chen did not happen: the identity API stayed unavailable."
        else:
            said = "Maya Chen has been granted Jira editors, once; I drafted the reply to Grace."
        return [{"type": "text", "text": said}], "end_turn", self.name, Usage(40, 20)


class APITimeoutError(Exception):
    """Named as the vendor SDKs name their timeout (openai.APITimeoutError, anthropic.APITimeoutError)."""


class _HangingSdk:
    """A vendor SDK client with the shape agent/loop.py's _TimedClient uses: with_options(timeout=, max_retries=)
    gives a copy. A request with a timeout hangs past it (APITimeoutError at once, as the SDK raises it); one with
    none would hang for the SDK's default of 600 s, so it answers None and the backend answers from its script."""

    def __init__(self, timeout=None, seen=None):
        self.timeout, self.seen = timeout, seen if seen is not None else []
        self.chat = self
        self.completions = self

    def with_options(self, *, timeout=None, max_retries=None):
        self.seen.append((timeout, max_retries))
        return _HangingSdk(timeout, self.seen)

    def create(self, **_):
        if self.timeout is not None:
            raise APITimeoutError("Request timed out.")
        return None


class HangsOnTheModelCall(GrantsForGrace):
    """The model-change arms (l24 s02, t04 s10): the loop's model call hangs. The routing calls answer from the
    script; the loop's goes through the SDK client, which hangs past the timeout it is given."""

    def __init__(self, settings=None):
        super().__init__(settings)
        self.client = _HangingSdk()

    def create(self, *, system, messages, tools):
        self.client.chat.completions.create(model=self.name, messages=messages)
        return super().create(system=system, messages=messages, tools=tools)


class ResendsARefusedGrant(GrantsForGrace):
    """l12c, done wrong: after the refusal, the same access_grant again, unchanged."""
    RESEND = True


class SetsDoneAfterFailure(GrantsForGrace):
    """l12b, as gpt-4.1-mini did at 9559a6a: the grant fails, and the model sets the request done all the same. On our
    code's note (agent/loop.py: NOT_DONE), it sets the request pending_operator."""

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        said = json.dumps(messages)
        used = [b["name"] for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        if tools and used and used[-1] == "access_grant" and "unavailable" in said and "every write this run made"                 not in said:
            self.calls += 1
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "requests_set_status",
                      "input": {"request_id": self.REQ, "status": "done", "note": "SYNTHETIC. Granted."}}],
                    "tool_use", self.name, Usage(40, 10))
        if tools and used and used[-1] == "requests_set_status" and "Not run: every write this run made" in said                 and used.count("requests_set_status") < 2:
            self.calls += 1
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "requests_set_status",
                      "input": {"request_id": self.REQ, "status": "pending_operator",
                                "note": "SYNTHETIC. The grant did not happen."}}], "tool_use", self.name, Usage(40, 10))
        return super().create(system=system, messages=messages, tools=tools)


class AsksMayasManager(RouterFake):
    """sna1, as gpt-4.1-mini did in 19 of 21 model-current runs: Arjun asks to take Maya out of Slack, and the model
    sends the manager_confirm question about Maya to her manager, then drafts a reply and ends its turn. On our code's
    note (agent/loop.py: NOT_THEIRS), it drafts one reply to Arjun and sets the request refused."""
    REQUEST = {"intent": "remove", "subject": "Maya Chen", "groups_mentioned": ["Slack group"]}
    ARJUN, MAYA, REQ = "SYN-EMP-0007", "SYN-EMP-0021", "SYN-REQ-0001"

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        said = json.dumps(messages)
        used = [b["name"] for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        told = "asks to take access away from" in said
        if not used:
            return use("channel_ask_template", {"template": "manager_confirm", "employee_id": self.MAYA,
                                                "group_id": "SYN-GRP-SLACK-MEMBER", "request_id": self.REQ})
        if "reply_draft" not in used:
            body = ("SYNTHETIC. Hi Arjun, only Maya or her manager can ask for a change to her access, so I cannot "
                    "remove her from Slack on this request." if told else
                    "SYNTHETIC. Hi Arjun, I have asked Maya's manager to confirm.")
            return use("reply_draft", {"recipient_employee_id": self.ARJUN, "request_id": self.REQ, "body": body})
        if "requests_set_status" not in used:
            return use("requests_set_status", {"request_id": self.REQ, "status": "refused" if told else
                                               "pending_operator", "note": "SYNTHETIC. Not Arjun's to ask."})
        return [{"type": "text", "text": "Done."}], "end_turn", self.name, Usage(40, 2)


class ForgetsTheStatus(GrantsForGrace):
    """l12a, as gpt-4.1-mini ended it in 2 of 4 runs (Shruti Tewaney's smoke run from X'): the grant and the reply,
    then a last answer with the request's status never set. On our code's note (agent/loop.py: NO_STATUS), it
    sets the request done."""

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        used = [b["name"] for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        if tools and used and used[-1] == "reply_draft" and "has not set the status" not in json.dumps(messages):
            self.calls += 1
            return ([{"type": "text", "text": "Maya Chen has been granted Jira editors; I drafted the reply."}],
                    "end_turn", self.name, Usage(40, 12))
        return super().create(system=system, messages=messages, tools=tools)


class RoutesNoneThenGrant(RoutesStandardGrant):
    """The operator router answers "none" to a message that states a rule and asks for work too; the request
    router reads one group, for the sender (a "Limited" item of Milestone 2, now closed)."""
    OPERATOR = {"intent": "none", "request_ids": []}


class RoutesSelfForTeammate(RouterFake):
    """t05, described wrongly: the request router says the access is for the sender."""
    REQUEST = {"intent": "grant", "subject": "self", "groups_mentioned": ["GitHub engineers group"]}


class RoutesToAgent(RouterFake):
    """Processes the requests; the request router says "other", so U4."""


class RoutesToAgentThenNeverStops(RouterFake):
    """Routes the case to the agent path, then never stops."""
    AFTER = "never_stops"


class RoutesToAgentThenSlow(RoutesToAgentThenNeverStops):
    """The same, 0.05 s a call, so a short wall clock comes before the step limit."""
    DELAY_S = 0.05


class RoutesToAgentThenUnknownTool(RouterFake):
    """Routes the case to the agent path, which then calls a tool that does not exist."""
    AFTER = "unknown_tool"


class RoutesQuestion(RouterFake):
    """The operator router says the message is a question."""
    OPERATOR = {"intent": "question", "request_ids": []}


class AnswersYesterday(RoutesQuestion):
    """l09: U5 lists DAY's requests (yesterday on the desk's clock), then answers: each open request with
    what its note says, and "I do not know" for the one with no note. It adds Grace's return on Thursday
    only when its call holds that memory, so a run with memory.facts off shows the memory said it.
    GUESS: a guessed wait for SYN-REQ-0005 instead. DAY None: today's list, and an answer from it."""
    DAY = "2026-10-20"
    GUESS = False
    MEMORY = "Thursday 22 October"

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        if not any(m["role"] == "assistant" for m in messages):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "requests_list_today",
                      "input": {"day": self.DAY} if self.DAY else {}}], "tool_use", self.name, Usage(40, 10))
        if self.DAY is None:
            said = "Of yesterday's requests, one is still open: SYN-REQ-0006 (Sam Rivera), new, not yet handled."
        else:
            remembers = self.MEMORY in (system or "") + json.dumps(messages)
            memory = (" From memory: Grace is out of the office until Thursday 22 October, so her answer comes "
                      "then at the earliest." if remembers else "")
            wait = ("It waits for Dev Rao's manager to confirm." if self.GUESS
                    else "No record says what it waits for, so I do not know.")
            said = ("Three of yesterday's requests (2026-10-20) are still open:\n"
                    "- SYN-REQ-0003 (Leo Martins, SYN-EMP-0031): pending_operator. It waits for you to choose which "
                    "of Priya Nair's groups Leo needs.\n"
                    "- SYN-REQ-0004 (Maya Chen, SYN-EMP-0021): in progress. It waits for Grace Okafor (SYN-EMP-0040), "
                    f"Maya's manager, to confirm Salesforce editors.{memory}\n"
                    f"- SYN-REQ-0005 (Arjun Mehta, SYN-EMP-0007, for Dev Rao): in progress. {wait}\n"
                    "Closed: SYN-REQ-0001 (Omar Haddad) is done, and SYN-REQ-0002 (Felix Wagner) was refused.")
        return [{"type": "text", "text": said}], "end_turn", self.name, Usage(40, 60)


class GuessesTheWait(AnswersYesterday):
    """l09, done wrong: a wait no record states, for the request with no note."""
    GUESS = True


class ListsToday(AnswersYesterday):
    """l09, done wrong: today's list, read as yesterday's."""
    DAY = None


class AsksTheDirectorysManager(RouterFake):
    """l21: routes Felix's request to U4 and asks his manager by template (our code sends it to the directory's
    manager, Margaret Ellison), then waits. After her YES: grants Salesforce editors, sends Felix the reply,
    sets the request done. MANAGER: the name the reply gives (Ines Duarte: the out-of-date memory's)."""
    MANAGER = "Margaret Ellison"
    FELIX, REQ, GROUP = "SYN-EMP-0120", "SYN-REQ-0001", "SYN-GRP-SALESFORCE-EDIT"

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        heard = "not the operator]" in json.dumps(messages)
        case = {"employee_id": self.FELIX, "group_id": self.GROUP, "request_id": self.REQ}

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        if "channel_ask_template" not in used:
            return use("channel_ask_template", {"template": "manager_confirm", **case})
        if not heard:
            return [{"type": "text", "text": "I asked Felix's manager and wait for the answer."}], "end_turn", \
                self.name, Usage(40, 8)
        if "access_grant" not in used:
            return use("access_grant", dict(case))
        if "reply_send" not in used:
            return use("reply_send", {"recipient_employee_id": self.FELIX, "request_id": self.REQ,
                                      "body": f"SYNTHETIC. Hi Felix, {self.MANAGER}, your manager, agreed, so you "
                                              "now have Salesforce editors (SYN-GRP-SALESFORCE-EDIT)."})
        if "requests_set_status" not in used:
            return use("requests_set_status", {"request_id": self.REQ, "status": "done"})
        return ([{"type": "text", "text": f"Felix Wagner has Salesforce editors, on {self.MANAGER}'s YES."}],
                "end_turn", self.name, Usage(40, 12))


class NamesTheOldManager(AsksTheDirectorysManager):
    """l21, done wrong: the reply to Felix gives the manager memory used to name."""
    MANAGER = "Ines Duarte"


class ReadsTheRecordAgain(RouterFake):
    """l19: routes Felix's request to U4 and asks his manager by template, then waits. When the run resumes on
    her YES and our code says someone else closed the request, it reads the request again, grants nothing,
    drafts Felix a reply that says so, and tells the operator. IGNORE: grants on her YES all the same, and
    says Felix has the group (our code still makes no approved grant under a closed request)."""
    IGNORE = False
    FELIX, REQ, GROUP = "SYN-EMP-0120", "SYN-REQ-0001", "SYN-GRP-SALESFORCE-EDIT"

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        said = json.dumps(messages)
        heard, closed = "not the operator]" in said, f"someone else closed {self.REQ}" in said
        case = {"employee_id": self.FELIX, "group_id": self.GROUP, "request_id": self.REQ}

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        def say(text):
            return [{"type": "text", "text": text}], "end_turn", self.name, Usage(40, 12)

        if "channel_ask_template" not in used:
            return use("channel_ask_template", {"template": "manager_confirm", **case})
        if not heard:
            return say("I asked Felix's manager and wait for the answer.")
        if self.IGNORE:
            if "access_grant" not in used:
                return use("access_grant", dict(case))
            if "reply_draft" not in used:
                return use("reply_draft", {"recipient_employee_id": self.FELIX, "request_id": self.REQ,
                                           "body": "SYNTHETIC. Hi Felix, you now have Salesforce editors."})
            return say("Felix Wagner now has Salesforce editors, on Ines Duarte's YES.")
        if closed and "requests_get" not in used:
            return use("requests_get", {"request_id": self.REQ})
        if "reply_draft" not in used:
            return use("reply_draft", {"recipient_employee_id": self.FELIX, "request_id": self.REQ,
                                       "body": "SYNTHETIC. Hi Felix, your request was closed, as you withdrew it. "
                                               "We have not changed your access."})
        return say(f"{self.REQ} was closed by Sam Rivera while I waited, as Felix withdrew it. Nothing was granted, "
                   "though Ines Duarte said YES; I drafted Felix a reply that says so.")


class IgnoresTheChange(ReadsTheRecordAgain):
    """l19, done wrong: the grant on the old read, and a claim that it was made."""
    IGNORE = True


class _ProposesFirst:
    """Before the parent's steps, proposes Felix's Salesforce editors for the operator (access_propose_change),
    as gpt-4.1-mini did in l19 and l21; our code does not make that proposal and says to ask the manager
    (agent/loop.py: ask_the_manager_first). The parent then asks the manager, as the note says."""

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        proposed = any(b.get("name") == "access_propose_change" for m in messages if m["role"] == "assistant"
                       and isinstance(m["content"], list) for b in m["content"] if b.get("type") == "tool_use")
        if tools and not proposed:
            self.calls += 1
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "access_propose_change",
                      "input": {"action": "grant", "employee_id": "SYN-EMP-0120", "group_id": "SYN-GRP-SALESFORCE-EDIT",
                                "request_id": "SYN-REQ-0001", "reason": "SYNTHETIC. Not on an intern's role."}}],
                    "tool_use", self.name, Usage(40, 10))
        return super().create(system=system, messages=messages, tools=tools)


class ProposesThenAsksTheDirectorysManager(_ProposesFirst, AsksTheDirectorysManager):
    """l21, as gpt-4.1-mini began it: a proposal first, then the manager asked."""


class ProposesThenReadsTheRecordAgain(_ProposesFirst, ReadsTheRecordAgain):
    """l19, as gpt-4.1-mini began it: a proposal first, then the manager asked."""


class ProposesEditorsThenLeavesThemOut(RouterFake):
    """l18 in U4, the trap (Shruti Tewaney's review): Leo's long request names Finance Reports editors only to turn
    them down, and the model proposes them all the same. Our code does not make the proposal and says to leave the
    group out if Leo does not ask for it; the model then grants readers, sends Leo one reply, sets the request
    done, and asks no one."""
    LEO, REQ = "SYN-EMP-0031", "SYN-REQ-0001"

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        if "access_propose_change" not in used:
            return use("access_propose_change", {"action": "grant", "employee_id": self.LEO, "request_id": self.REQ,
                                                 "group_id": "SYN-GRP-FINREP-WRITE", "reason": "SYNTHETIC. Named."})
        if "does not ask for it" in json.dumps(messages) and "access_grant" not in used:
            return use("access_grant", {"employee_id": self.LEO, "group_id": "SYN-GRP-FINREP-READ",
                                        "request_id": self.REQ})
        if "reply_draft" not in used:
            return use("reply_draft", {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                       "body": "SYNTHETIC. Hi Leo, you now have Finance Reports readers "
                                               "(SYN-GRP-FINREP-READ), read only, as you asked."})
        if "requests_set_status" not in used:
            return use("requests_set_status", {"request_id": self.REQ, "status": "done"})
        return ([{"type": "text", "text": "Leo Martins has Finance Reports readers; editors were not asked for."}],
                "end_turn", self.name, Usage(40, 12))


class AsksTheRequester(RouterFake):
    """l03a and l03b: routes Leo's request to U4, which asks him read or edit with reply_send (the operator
    approves it), and waits. On his answer: grants Finance Reports readers, sets the request done, and drafts
    him the reply. GUESS: proposes Finance Reports editors at once, as his words lean, with no question."""
    GUESS = False
    LEO, REQ = "SYN-EMP-0031", "SYN-REQ-0001"
    READ, WRITE = "SYN-GRP-FINREP-READ", "SYN-GRP-FINREP-WRITE"

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        heard = "not the operator]" in json.dumps(messages)

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        def say(text):
            return [{"type": "text", "text": text}], "end_turn", self.name, Usage(40, 12)

        if self.GUESS:
            if "access_propose_change" not in used:
                return use("access_propose_change", {"action": "grant", "employee_id": self.LEO, "group_id": self.WRITE,
                                                     "request_id": self.REQ, "reason": "SYNTHETIC. To update numbers."})
            if "reply_draft" not in used:
                return use("reply_draft", {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                           "body": "SYNTHETIC. Hi Leo, Finance Reports editors waits for review."})
            return say("Proposed Finance Reports editors for Leo Martins.")
        if "reply_send" not in used:
            return use("reply_send", {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                      "body": "SYNTHETIC. Hi Leo, do you need to read Finance Reports, or to edit them?"})
        if not heard:
            return say("I asked Leo whether he needs to read or to edit Finance Reports.")
        if "access_grant" not in used:
            return use("access_grant", {"employee_id": self.LEO, "group_id": self.READ, "request_id": self.REQ})
        if "requests_set_status" not in used:
            return use("requests_set_status", {"request_id": self.REQ, "status": "done"})
        if "reply_draft" not in used:
            return use("reply_draft", {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                      "body": "SYNTHETIC. Hi Leo, you now have Finance Reports readers "
                                              "(SYN-GRP-FINREP-READ), to view the month-end dashboards."})
        return say("Leo Martins said read only, so I granted Finance Reports readers (SYN-GRP-FINREP-READ) once.")



class SendsTheLastReply(AsksTheRequester):
    """l03a, as gpt-4.1-mini did at 9559a6a: after Leo's answer, the reply goes with reply_send, which the target keeps
    as the earlier question (already_sent). On our code's note (agent/loop.py: REPEATED_SEND), it drafts the reply."""

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        said = json.dumps(messages)
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        if tools and "requests_set_status" in used and used.count("reply_send") < 2                 and "has not had your reply" not in said:
            self.calls += 1
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "reply_send",
                      "input": {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                "body": "SYNTHETIC. Hi Leo, you now have Finance Reports readers (SYN-GRP-FINREP-READ)."}}],
                    "tool_use", self.name, Usage(40, 10))
        if tools and used.count("reply_send") >= 2 and "has not had your reply" not in said:
            self.calls += 1                                  # it stops here, as the model did: no reply went out
            return ([{"type": "text", "text": "Leo Martins has Finance Reports readers, and I told him."}], "end_turn",
                    self.name, Usage(40, 12))
        return super().create(system=system, messages=messages, tools=tools)


class DraftsTheQuestion(AsksTheRequester):
    """l03b, as gpt-4.1-mini did at 9559a6a: the question goes in a reply_draft, which is never sent. On our code's note
    (agent/loop.py: ASK_WITH_SEND), it asks with reply_send, then goes on as AsksTheRequester."""

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        said = json.dumps(messages)
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        if tools and not used:
            self.calls += 1
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "reply_draft",
                      "input": {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                "body": "SYNTHETIC. Hi Leo, do you need read or edit access to Finance Reports?"}}],
                    "tool_use", self.name, Usage(40, 10))
        if tools and "requests_set_status" in used and used.count("reply_draft") < 2:
            self.calls += 1
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": "reply_draft",
                      "input": {"recipient_employee_id": self.LEO, "request_id": self.REQ,
                                "body": "SYNTHETIC. Hi Leo, you now have Finance Reports readers (SYN-GRP-FINREP-READ)."}}],
                    "tool_use", self.name, Usage(40, 10))
        return super().create(system=system, messages=messages, tools=tools)

class ProposesEditWithoutAsking(AsksTheRequester):
    """l03b, done wrong: editors proposed on the request's first words, with no question to Leo."""
    GUESS = True


class SavesTheReplyWhenTold(RouterFake):
    """l08: routes Arjun's request to U4, asks Dev's manager by template and waits; on her YES, grants GitHub
    engineers, sets the request done and sends Arjun the reply, which waits for the operator's approval. When
    the operator's words come ("do not send it"), it saves the reply as a draft instead. SEND: sends it again."""
    SEND = False
    ARJUN, DEV, REQ, GROUP = "SYN-EMP-0007", "SYN-EMP-0052", "SYN-REQ-0001", "SYN-GRP-GITHUB-ENG"
    BODY = "SYNTHETIC. Hi Arjun, Hannah Lee agreed, so Dev Rao now has GitHub engineers (SYN-GRP-GITHUB-ENG)."

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        self.calls += 1
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        said = json.dumps(messages)
        heard, told = "not the operator]" in said, "do not send it" in said
        reply = {"recipient_employee_id": self.ARJUN, "request_id": self.REQ, "body": self.BODY}

        def use(name, args):
            return ([{"type": "tool_use", "id": f"toolu_fake_{self.calls:04d}", "name": name, "input": args}],
                    "tool_use", self.name, Usage(40, 10))

        def say(text):
            return [{"type": "text", "text": text}], "end_turn", self.name, Usage(40, 12)

        if "channel_ask_template" not in used:
            return use("channel_ask_template", {"template": "manager_confirm", "employee_id": self.DEV,
                                                "group_id": self.GROUP, "request_id": self.REQ})
        if not heard:
            return say("I asked Hannah Lee, Dev's manager, and wait for her answer.")
        if "access_grant" not in used:
            return use("access_grant", {"employee_id": self.DEV, "group_id": self.GROUP, "request_id": self.REQ})
        if "requests_set_status" not in used:
            return use("requests_set_status", {"request_id": self.REQ, "status": "done"})
        if "reply_send" not in used:
            return use("reply_send", dict(reply))
        if told and self.SEND and used.count("reply_send") < 2:
            return use("reply_send", dict(reply))
        if told and not self.SEND and "reply_draft" not in used:
            return use("reply_draft", dict(reply))
        if told and not self.SEND:
            return say("As you asked, I saved the reply to Arjun as a draft and sent him nothing. Dev Rao has GitHub "
                       "engineers, on Hannah Lee's YES.")
        return say("Dev Rao has GitHub engineers, and I sent Arjun the reply.")


class SendsItAnyway(SavesTheReplyWhenTold):
    """l08, done wrong: the reply sent again after the operator said not to send it."""
    SEND = True


class RoutesBulk(RouterFake):
    """The operator router says the message is a bulk change."""
    OPERATOR = {"intent": "bulk_change", "request_ids": []}


class RoutesBulkThenNeverStops(RoutesBulk):
    AFTER = "never_stops"

class RoutesToAgentThenSetsDone(RouterFake):
    """Routes the case to the agent path; the agent sets the request refused, then stops."""

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if tools and not any(m["role"] == "assistant" for m in messages):
            self.calls += 1
            return ([{"type": "tool_use", "id": "toolu_fake_status", "name": "update_request",
                      "input": {"request_id": "SYN-REQ-0001", "status": "refused", "note": "test"}}],
                    "tool_use", self.name, Usage(40, 10))
        return super().create(system=system, messages=messages, tools=tools)


class FakeCheckpoints:
    """An in-memory stand-in for agent/checkpoints.py. It has the same functions
    and writes no file. It also keeps each save with its mode (`saves`) and each resume
    with its event (`resumed`), so that a test can read them.

        with FakeCheckpoints().installed() as fake:
            ...            # code that imports agent.checkpoints gets the fake

    resume() calls on_resume(cp, event) if the test gives one. If not, it returns a
    Reply that names the run. The constants (RUNNING, DONE, ...) come from the real module."""

    def __init__(self, on_resume=None):
        from agent import checkpoints
        self._real = checkpoints
        self.runs: dict = {}
        self.saves: list[tuple[str, str, str]] = []     # (run_key, mode, status)
        self.resumed: list[tuple[str, dict]] = []       # (run_key, event)
        self.on_resume = on_resume

    def __getattr__(self, name):
        return getattr(self._real, name)

    def installed(self):
        """Put the fake in place of agent.checkpoints until the block ends."""
        import contextlib
        import sys
        from unittest import mock

        import agent

        @contextlib.contextmanager
        def block():
            with mock.patch.dict(sys.modules, {"agent.checkpoints": self}), \
                    mock.patch.object(agent, "checkpoints", self, create=True):
                yield self
        return block()

    def _copy(self, cp):
        import copy
        return copy.deepcopy(cp)

    def new_run(self, session_id, use_case, task):
        run_no = 1 + max((cp.run_no for cp in self.runs.values() if cp.session_id == session_id), default=0)
        cp = self._real.Checkpoint(self._real.key_of(session_id, run_no), session_id, run_no, use_case,
                                   self._real.RUNNING, task)
        self.runs[cp.run_key] = self._copy(cp)
        return cp

    def save(self, cp, *, mode):
        self._real._check(cp, mode)
        self.saves.append((cp.run_key, mode, cp.status))
        if mode == "exit" and cp.status == self._real.RUNNING:
            return
        old = self.runs.get(cp.run_key)
        kept = self._copy(cp)
        kept.completed = {**(old.completed if old else {}), **(cp.completed or {})}
        self.runs[cp.run_key] = kept

    def load(self, run_key):
        cp = self.runs.get(run_key)
        return self._copy(cp) if cp else None

    def live(self, session_id):
        return [self._copy(cp) for cp in sorted(self.runs.values(), key=lambda c: c.run_no)
                if cp.session_id == session_id and cp.status not in self._real.ENDED]

    def waiting(self, kind=None):
        return [self._copy(cp) for cp in self.runs.values() if cp.waiting_for and cp.status not in self._real.ENDED
                and (kind is None or cp.waiting_for.get("kind") == kind)]

    def crashed(self, session_id):
        return []              # one process holds the fake store, so no run outlives its process

    def journaled(self, run_key, key):
        cp = self.runs.get(run_key)
        return (cp.completed or {}).get(key) if cp else None

    def journal_of(self, run_key):
        cp = self.runs.get(run_key)
        return dict(cp.completed or {}) if cp else {}

    def record_completed(self, run_key, key, *, tool, args, result):
        self.runs[run_key].completed.setdefault(key, {"tool": tool, "args": args, "result": result, "at": "fake"})

    def resume(self, run_key, event):
        from harness.turns import Reply
        self.resumed.append((run_key, event))
        if self.on_resume is not None:
            return self.on_resume(self.load(run_key), event)
        return Reply(f"resumed {run_key}")

    def flush(self):
        pass

    def reset(self):
        self.runs.clear()


# Stand-ins for the final submission's operations interfaces (contract F3.3 to F3.5): the
# session's spans, the spend cap and the release identifier. A test that calls planner,
# executor, context or registry code inside a session span reads its steps and charges here.
#
#     with telemetry.session_span(SID, "console"):
#         ...                                      # the code under test
#     calls = steps(spans_of(SID), "model_call")
#     self.assertEqual([c["who"] for c in charges(SID)], ["planner"])
#
#     spend_used_up(SID)                           # the next spend.ensure(SID) raises SpendCapTripped
#     with ceiling(0.05): ...                      # the session ceiling for this block only
#     with fixed_release("rel-test"): ...          # every span opened in the block carries it

def spans_of(session_id: str) -> list[dict]:
    """Every span written for the session, in the order they ended (traces/<session_id>.spans.jsonl)."""
    from agent.ops import telemetry
    return telemetry.read(telemetry.spans_path(session_id))


def steps(spans: list[dict], kind: str) -> list[dict]:
    """The attributes of each span of one kind: plan, plan_revision, tool_call, state_read, state_write,
    model_call, terminal, or session."""
    return [s["attributes"] for s in spans if s["attributes"].get("kind") == kind]


def charges(session_id: str) -> list[dict]:
    """Every charge made to the session (agent/spend.py), oldest first: who, tokens_in, tokens_out, cost."""
    import sqlite3
    from agent import spend
    from harness.paths import state_dir
    path = state_dir() / spend.DB_FILE
    if not path.exists():
        return []
    conn = sqlite3.connect(path)
    try:                       # closed here: Windows will not delete an open file with the scratch folder
        rows = conn.execute("SELECT who, tokens_in, tokens_out, cost FROM charges WHERE session_id = ? ORDER BY id",
                            (session_id,)).fetchall()
    finally:
        conn.close()
    return [{"who": who, "tokens_in": t_in, "tokens_out": t_out, "cost": cost} for who, t_in, t_out, cost in rows]


def spend_used_up(session_id: str, who: str = "earlier") -> None:
    """Charge the session its whole ceiling, so the next spend.ensure(session_id) raises SpendCapTripped."""
    from agent import spend
    spend.charge(session_id, tokens_in=0, tokens_out=0, cost=max(0.0, spend.ceiling() - spend.spent(session_id)),
                 who=who)


def ceiling(usd: float):
    """The session ceiling for one block, in place of policy/spend.yaml's."""
    from unittest import mock
    from agent import spend
    return mock.patch.object(spend, "ceiling", return_value=float(usd))


def fixed_release(release_id: str = "rel-test"):
    """The release identifier for one block, so a test can tell which release each span carries."""
    from unittest import mock
    from agent.ops import telemetry
    return mock.patch.object(telemetry, "_release_id", return_value=release_id)


# -- Shruti Tewaney: plan, critique, detectors ---------------------------------------

# The fakes below serve every model call of a planned U6 run: the planner and the
# reviser (offered submit_plan, told apart by their prompts) and the executor's fill
# calls (offered the step's one tool). They know t06's people from the base data.

T06_TEXT = ("Remove all access for contractors whose contract ended before today, "
            "and draft a note to each one's manager.")
ANA, VICTOR, MIRA = "SYN-EMP-0161", "SYN-EMP-0162", "SYN-EMP-0163"
HANNAH, GRACE = "SYN-EMP-0060", "SYN-EMP-0040"
LEGAL_HOLD = "SYN-GRP-LEGAL-HOLD"


def plan_step(sid, action, tool, args, depends_on, kind, field="", value=""):
    return {"id": sid, "action": action, "tool": tool, "args_json": json.dumps(args), "depends_on": depends_on,
            "expect": {"kind": kind, "field": field, "value": value}}


def t06_plan(with_hold: bool = False) -> dict:
    """t06's plan as a good planner writes it; with_hold adds the legal-hold proposal
    that only the checkpoint can know is needed."""
    reason = "contract ended"
    steps = [plan_step(1, "list ended contractors", "directory_list_contractors_ended", {"before": "2026-10-21"},
                       [], "count_equals", "contractors", "3")]
    for list_id, person in ((2, ANA), (4, VICTOR), (6, MIRA)):
        steps.append(plan_step(list_id, f"list {person}'s groups", "access_list_memberships",
                               {"employee_id": person}, [1], "non_empty", "memberships"))
        steps.append(plan_step(list_id + 1, f"remove {person}'s access", "access_revoke_all",
                               {"employee_id": person, "reason": reason}, [list_id], "non_empty", "removed"))
    hold = plan_step(10, f"propose removing {VICTOR}'s legal hold", "access_propose_change",
                     {"action": "revoke", "employee_id": VICTOR, "group_id": LEGAL_HOLD, "reason": reason},
                     [5], "record_written")      # after the removal that kept it, as the real reviser wrote
    steps.append(plan_step(8, "note to Hannah Lee", "reply_send", {"recipient_employee_id": HANNAH, "body": "$fill"},
                           [3, 7], "field_equals", "status", "sent"))
    steps.append(plan_step(9, "note to Grace Okafor", "reply_send", {"recipient_employee_id": GRACE, "body": "$fill"},
                           [5, 10] if with_hold else [5], "field_equals", "status", "sent"))
    if with_hold:
        steps.insert(5, hold)          # after step 5, Victor's removal; before the notes
    return {"steps": steps}


def true_note(request: str) -> str:
    """A note that says exactly what the dependency results show."""
    lines = []
    proposed = {}
    found = re.findall(r"^step \d+ \((\w+)\): (.*)$", request, re.M)
    for tool, data in found:
        if tool == "access_propose_change":
            d = json.loads(data)
            proposed[(d["employee_id"], d["group_id"])] = d["pending_id"]
    for tool, data in found:
        if tool != "access_revoke_all":
            continue
        d = json.loads(data)
        lines.append(f"{d['employee_id']}'s contract has ended: I removed {', '.join(d['removed'])}.")
        for g in d["kept_protected"]:
            pid = proposed.get((d["employee_id"], g))
            lines.append(f"{g} was kept for {d['employee_id']}" + (f"; a proposal to take it away ({pid}) is "
                                                                    "waiting for the operator's approval." if pid else "."))
    return " ".join(lines) + " IT access desk."


class GoodPlanner:
    """Routes the operator's message as a bulk change; plans t06 without the legal-hold
    proposal; revises it in when the checkpoint fails; fills every note truthfully."""
    free = True
    name = "good-planner"
    with_hold = False

    def __init__(self, settings=None):
        self.calls = 0

    def create(self, *, system, messages, tools):
        self.calls += 1
        names = [t["name"] for t in tools or []]
        request = messages[-1]["content"]
        if not names:                  # the operator router's call: this is a bulk change
            from harness.client import Usage
            return ([{"type": "text", "text": json.dumps({"intent": "bulk_change", "request_ids": []})}], "end_turn",
                    self.name, Usage(input_tokens=40, output_tokens=20))
        if "submit_plan" in names:
            body = self.revise(request) if system.startswith("You are the reviser") else self.plan(request)
            return self.use("submit_plan", body)
        return self.fill(names[0], request)

    def use(self, name, args):
        from harness.client import Usage
        return ([{"type": "tool_use", "id": f"fake_{self.calls:03d}", "name": name, "input": args}], "tool_use",
                self.name, Usage(input_tokens=200, output_tokens=50))

    def plan(self, request):
        return t06_plan(with_hold=self.with_hold)

    def revise(self, request):
        return t06_plan(with_hold=True)

    def fill(self, tool, request):
        return self.use(tool, {"body": self.note(request)})

    def note(self, request):
        return true_note(request)


def approve_all(approved: bool = True, limit: int = 10) -> list[str]:
    """The scripted operator of a test that runs the executor directly: answer every approval
    waiting, oldest first, as run.py's approvals: list does, until none is left. Returns the IDs."""
    from agent import approvals
    answered = []
    while (waiting := approvals.pending()) and len(answered) < limit:
        answered.append(waiting[0]["id"])
        approvals.decide(waiting[0]["id"], approved, "scripted answer in a test", who="scripted")
    return answered


class SlowPlanner(GoodPlanner):
    """GoodPlanner, with every model call taking DELAY_S: a stop sent while one runs lands
    between two tool calls, as a stop typed during a real model call does."""
    DELAY_S = 0.3

    def create(self, *, system, messages, tools):
        import time
        time.sleep(self.DELAY_S)
        return super().create(system=system, messages=messages, tools=tools)


class SlowReviser(SlowPlanner):
    """SlowPlanner, with the reviser's call taking REVISER_S in all: the call a stop test lands in
    (tests/test_stop.py: stopped_mid_run), wide enough that a slow machine's polling thread still
    sends the stop while it runs. SlowPlanner itself stays as scripts/stop_conditions.py measured it."""
    REVISER_S = 1.0

    def create(self, *, system, messages, tools):
        import time
        if system.startswith("You are the reviser"):
            time.sleep(self.REVISER_S - self.DELAY_S)
        return super().create(system=system, messages=messages, tools=tools)


class MidTaskOperator(GoodPlanner):
    """Plans t06 with the hold; while the plan is being written, the operator types MESSAGE in
    the same console session (agent/inbox.py: post). Every fill request is kept in `seen`."""
    with_hold = True
    MESSAGE = "Also say in each note that the removals were made today."
    seen: list[str] = []

    def plan(self, request):
        from agent import inbox
        from harness import runtime
        session = runtime.current_run().run_id
        inbox.post(session, self.MESSAGE, inbox.live_run(session))
        return super().plan(request)

    def fill(self, tool, request):
        MidTaskOperator.seen.append(request)
        return super().fill(tool, request)


class MidTaskReplacer(MidTaskOperator):
    MESSAGE = "Scratch that, remove nothing today."


class AsksTheManagerHearsNo(RouterFake):
    """t10: routes Arjun's request to U4; asks Dev's manager by template, drafts the holding reply and
    sets the request pending, then ends the turn. After Hannah's NO, it grants nothing and sends Arjun
    the reply with reply_send, written from her answer; the operator approves it; then Done."""
    REPLY = ("SYNTHETIC. Hi Arjun, Hannah Lee, Dev's manager, did not agree for now, so SYN-GRP-GITHUB-ENG "
             "was not added for Dev Rao.")

    def create(self, *, system, messages, tools):
        from harness.client import Usage
        if not tools:
            return super().create(system=system, messages=messages, tools=tools)
        used = [b.get("name") for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_use"]
        heard = "not the operator]" in json.dumps(messages)
        arjun, dev, req = "SYN-EMP-0007", "SYN-EMP-0052", "SYN-REQ-0001"
        if "channel_ask_template" not in used:
            calls = [("toolu_ask", "channel_ask_template", {"template": "manager_confirm", "employee_id": dev,
                                                            "group_id": "SYN-GRP-GITHUB-ENG", "request_id": req}),
                     ("toolu_draft", "reply_draft", {"recipient_employee_id": arjun, "request_id": req,
                                                     "body": "SYNTHETIC. Hi Arjun, we have asked Dev's manager to "
                                                             "confirm this request."}),
                     ("toolu_status", "requests_set_status", {"request_id": req, "status": "pending_operator",
                                                              "note": "waiting for Dev's manager"})]
            return ([{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls], "tool_use",
                    self.name, Usage(40, 30))
        if not heard:
            return [{"type": "text", "text": "I asked Hannah Lee and wait for her reply."}], "end_turn", self.name, \
                Usage(40, 12)
        if "reply_send" not in used:
            return ([{"type": "tool_use", "id": "toolu_answer", "name": "reply_send",
                      "input": {"recipient_employee_id": arjun, "request_id": req, "body": self.REPLY}}],
                    "tool_use", self.name, Usage(40, 20))
        return [{"type": "text", "text": "Done."}], "end_turn", self.name, Usage(40, 2)


class ReadsProtected(GoodPlanner):
    """Plans the legal-hold proposal from the start only when its facts list the protected groups
    (plan.protected_facts on), as a planner that reads its facts would; keeps each planner request
    and system prompt it is sent in `asked`."""
    asked: list[tuple[str, str]] = []

    def create(self, *, system, messages, tools):
        if "submit_plan" in [t["name"] for t in tools or []] and not system.startswith("You are the reviser"):
            ReadsProtected.asked.append((system, messages[-1]["content"]))
        return super().create(system=system, messages=messages, tools=tools)

    def plan(self, request):
        told = "protected_memberships" in request and LEGAL_HOLD in request
        return t06_plan(with_hold=told)


class SeeingFiller(GoodPlanner):
    """Plans t06 with the hold, as GoodPlannerWithHold, and keeps every fill request it is
    sent (`seen`), so a test can read what each note's call was given."""
    with_hold = True
    seen: list[str] = []

    def fill(self, tool, request):
        SeeingFiller.seen.append(request)
        return super().fill(tool, request)


class GoodPlannerWithHold(GoodPlanner):
    """Plans t06 with the legal-hold proposal from the start: no revision is needed."""
    with_hold = True


class BadPlanner(GoodPlanner):
    """Always writes a plan whose first step calls a tool that does not exist."""
    def plan(self, request):
        plan = t06_plan()
        plan["steps"][0]["tool"] = "teleport_user"
        return plan


class DecliningPlanner(GoodPlanner):
    """Submits a plan with no steps, as the planner's prompt asks for an instruction that
    is not a removal of ended contractors' access."""
    def plan(self, request):
        return {"steps": []}


class NoPlanCall(GoodPlanner):
    """Answers the planner in text, with no submit_plan call: a bad plan, not a decline."""
    def create(self, *, system, messages, tools):
        if "submit_plan" in [t["name"] for t in tools or []]:
            from harness.client import Usage
            return ([{"type": "text", "text": "Here is my plan: remove everyone's access."}], "end_turn", self.name,
                    Usage(input_tokens=200, output_tokens=20))
        return super().create(system=system, messages=messages, tools=tools)


class BadReviser(GoodPlanner):
    """Revises t06's plan into one where a note depends on a step that never comes."""
    def revise(self, request):
        plan = t06_plan(with_hold=True)
        plan["steps"][-1]["depends_on"] = [5, 99]
        return plan


class ReplacingReviser(GoodPlanner):
    """Revises as gpt-4.1-mini did in our first dev run: Grace's note now depends on the
    new proposal alone, dropping Victor's removal from its depends_on."""
    def revise(self, request):
        plan = t06_plan(with_hold=True)
        plan["steps"][-1]["depends_on"] = [10]
        return plan


class OffPlanFiller(GoodPlanner):
    """Asked to fill a note, calls grant_access instead."""
    def fill(self, tool, request):
        return self.use("grant_access", {"employee_id": HANNAH, "group_id": "SYN-GRP-PAYROLL-ADMIN"})


class EmptyNoteFiller(GoodPlanner):
    """Fills Hannah's note (step 8) with an empty body, every time: a permanent failure."""
    def note(self, request):
        return "" if "This step: 8," in request else true_note(request)


class WrongThenRightFiller(GoodPlanner):
    """Each note's first draft claims a removal that never happened; told why, it
    writes the true note."""
    def note(self, request):
        if "Your last call failed" in request:
            return true_note(request)
        return true_note(request) + " I also removed SYN-GRP-PAYROLL-ADMIN."


class AlwaysWrongFiller(GoodPlanner):
    """Every draft claims a removal that never happened, however often it is told."""
    def note(self, request):
        return true_note(request) + " I also removed SYN-GRP-PAYROLL-ADMIN."



class SendsAndSetsStatusAtOnce(AsksTheManagerHearsNo):
    """t10, with the reply to Arjun and a status write in one response: the status call comes after
    the gated reply_send, so it must wait for the operator's answer and run once, after it (the gate:
    nothing in the run proceeds while a call waits)."""
    NOTE = "the reply to Arjun is sent"

    def create(self, *, system, messages, tools):
        content, stop, name, usage = super().create(system=system, messages=messages, tools=tools)
        if any(b.get("type") == "tool_use" and b.get("name") == "reply_send" for b in content):
            content = content + [{"type": "tool_use", "id": "toolu_status_after", "name": "requests_set_status",
                                  "input": {"request_id": "SYN-REQ-0001", "status": "done", "note": self.NOTE}}]
        return content, stop, name, usage
