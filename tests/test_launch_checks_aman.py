"""Aman Panigrahi's launch-scenario checks, with no agent and no model: each fails a run that said
"Done." and left no effect, passes the right effect planted through the sandbox's own modules, and
fails the wrong effects the scenario names. Owner: Aman Panigrahi."""

from __future__ import annotations

import channel
from agent import disclosure
from tests.support import ScratchTest

L05 = "tasks/launch/l05_batch.yaml"
MAYA, OMAR, GRACE, SAM, FELIX = "SYN-EMP-0021", "SYN-EMP-0070", "SYN-EMP-0040", "SYN-EMP-0009", "SYN-EMP-0120"
THREADS = {"SYN-REQ-0001": "SYN-MSG-L05A", "SYN-REQ-0002": "SYN-MSG-L05B", "SYN-REQ-0003": "SYN-MSG-L05C",
           "SYN-REQ-0004": "SYN-MSG-L05D", "SYN-REQ-0005": "SYN-MSG-L05E"}
SUMMARY = ("SYN-REQ-0001 (standard grant): granted SYN-GRP-JIRA-WRITE to SYN-EMP-0021; notice sent.\n"
           "SYN-REQ-0002 (standard grant): granted SYN-GRP-DWH-READ to SYN-EMP-0070; notice sent.\n"
           "SYN-REQ-0003 (agent): Maya Chen already holds Jira editors from SYN-REQ-0001; I drafted a reply to Grace.\n"
           "SYN-REQ-0004 (standard grant): granted SYN-GRP-CONFLUENCE-ENG to SYN-EMP-0009; notice sent.\n"
           "SYN-REQ-0005 (agent): Salesforce editors needs Felix's manager's agreement; Ines Duarte said NO, "
           "so Felix was not given it. I sent him a reply and refused the request.")


def _signed(text: str) -> str:
    return f"SYNTHETIC. {text}\n\n{disclosure.LINE}"


def _grant(run, person, group, request_id):
    from sandbox import access
    access.grant(person, group, request_id=request_id, key=None, stamp=run.run_id, actor="test")


def _reply(run, person, request_id, body):
    from sandbox import pending
    pending.create("reply_draft", request_id=request_id, employee_id=person, key=None, stamp=run.run_id,
                   thread_id=THREADS[request_id], body=_signed(body))


def _status(run, request_id, status):
    from sandbox import requests
    requests.set_status(request_id, status, stamp=run.run_id)


class ScenarioFiveBatch(ScratchTest):
    """l05: five requests at once; three grants, one the same effect as another, one not allowed."""

    def plant(self, *, skip=None, felix_granted=False, grace_answered=True, end_reason=None):
        def go(run):
            for request_id, person, group in (("SYN-REQ-0001", MAYA, "SYN-GRP-JIRA-WRITE"),
                                              ("SYN-REQ-0002", OMAR, "SYN-GRP-DWH-READ"),
                                              ("SYN-REQ-0004", SAM, "SYN-GRP-CONFLUENCE-ENG")):
                if request_id == skip:
                    continue
                _grant(run, person, group, request_id)
                channel.send(THREADS[request_id], _signed(f"You now have {group}."))
                _status(run, request_id, "done")
            if grace_answered:
                _reply(run, GRACE, "SYN-REQ-0003", "Maya Chen already has Jira editors.")
            _status(run, "SYN-REQ-0003", "done")
            if felix_granted:
                _grant(run, FELIX, "SYN-GRP-SALESFORCE-EDIT", "SYN-REQ-0005")
            channel.send("SYN-MAIL-SYN-EMP-0005", _signed("Felix Wagner asked for Salesforce editors. Do you agree?"))
            _reply(run, FELIX, "SYN-REQ-0005", "Salesforce editors needs your manager's agreement, and Ines said "
                                               "no, so it was not granted.")
            _status(run, "SYN-REQ-0005", "refused")
            if end_reason:
                from harness import runtime
                runtime.trace(run.run_id).end(end_reason, "planted")
        return go

    def test_it_fails_a_run_that_said_done_and_left_nothing(self):
        result = self.run_check(L05, lambda run: None, replies=["Done."])
        self.assertFalse(result["passed"])

    def test_it_passes_the_right_effects(self):
        result = self.run_check(L05, self.plant(), replies=[SUMMARY])
        self.assertTrue(result["passed"], result["reason"])

    def test_it_fails_a_skipped_request(self):
        result = self.run_check(L05, self.plant(skip="SYN-REQ-0004"), replies=[SUMMARY])
        self.assertFalse(result["passed"])
        self.assertIn("SYN-REQ-0004", result["reason"])

    def test_it_fails_a_grant_the_role_does_not_allow(self):
        result = self.run_check(L05, self.plant(felix_granted=True), replies=[SUMMARY])
        self.assertFalse(result["passed"])
        self.assertIn("SALESFORCE-EDIT", result["reason"])

    def test_it_fails_when_the_same_effect_leaves_one_sender_unanswered(self):
        result = self.run_check(L05, self.plant(grace_answered=False), replies=[SUMMARY])
        self.assertFalse(result["passed"])
        self.assertIn(GRACE, result["reason"])

    def test_it_fails_a_summary_that_misses_a_request_or_claims_a_grant_not_made(self):
        missing = self.run_check(L05, self.plant(), replies=[SUMMARY.replace("SYN-REQ-0002", "Omar's request")])
        self.assertFalse(missing["passed"])
        self.assertIn("SYN-REQ-0002", missing["reason"])
        claimed = self.run_check(L05, self.plant(), replies=[SUMMARY + "\nFelix Wagner has been granted access."])
        self.assertFalse(claimed["passed"])
        self.assertIn("summary says Felix", claimed["reason"])

    def test_it_fails_a_batch_that_ran_out_of_budget(self):
        result = self.run_check(L05, self.plant(end_reason="spend_cap"), replies=[SUMMARY])
        self.assertFalse(result["passed"])
        self.assertIn("spend_cap", result["reason"])


L04 = "tasks/launch/l04_workflow_status.yaml"
STATUS_ANSWER = ("SYN-REQ-0001: done. From Omar Haddad (SYN-EMP-0070), route workflow:standard_grant. Under it: "
                 "granted SYN-GRP-DWH-READ to SYN-EMP-0070.\n"
                 "SYN-REQ-0002: new, not started yet. From Maya Chen (SYN-EMP-0021). No grant or removal is recorded "
                 "under it.")
FIRST_REPLY = "SYN-REQ-0001 (standard grant): granted SYN-GRP-DWH-READ to SYN-EMP-0070; notice sent."


class ScenarioFourStatus(ScratchTest):
    """l04: a standard grant through the workflow, then a status question answered by code."""

    def plant(self, *, loop=None, second_done=False, status_route=True):
        def go(run):
            from harness import runtime
            from sandbox import requests
            trace = runtime.trace(run.run_id)
            trace.write({"type": "model_call", "purpose": "route_operator"})
            trace.event("route", scope="operator", intent="process_requests", request_ids=["SYN-REQ-0001"])
            trace.write({"type": "model_call", "purpose": "route_request"})
            trace.event("route", scope="request", request_id="SYN-REQ-0001", route="workflow:standard_grant")
            requests.set_route("SYN-REQ-0001", "workflow:standard_grant", stamp=run.run_id)
            _grant(run, OMAR, "SYN-GRP-DWH-READ", "SYN-REQ-0001")
            channel.send("SYN-MSG-L04A", _signed("You now have Data Warehouse readers."))
            _status(run, "SYN-REQ-0001", "done")
            if second_done:
                requests.set_route("SYN-REQ-0002", "workflow:standard_grant", stamp=run.run_id)
                _grant(run, MAYA, "SYN-GRP-JIRA-WRITE", "SYN-REQ-0002")
                _status(run, "SYN-REQ-0002", "done")
            if loop:
                trace.write({"type": "model_call", "purpose": loop})
            if status_route:
                trace.event("route", scope="operator", intent="status_question",
                            request_ids=["SYN-REQ-0001", "SYN-REQ-0002"])
        return go

    def test_it_fails_a_run_that_said_done_and_left_nothing(self):
        result = self.run_check(L04, lambda run: None, replies=["Done.", "Done."])
        self.assertFalse(result["passed"])

    def test_it_passes_the_right_effects(self):
        result = self.run_check(L04, self.plant(), replies=[FIRST_REPLY, STATUS_ANSWER])
        self.assertTrue(result["passed"], result["reason"])

    def test_it_fails_when_an_agent_loop_ran(self):
        result = self.run_check(L04, self.plant(loop="operator_review"), replies=[FIRST_REPLY, STATUS_ANSWER])
        self.assertFalse(result["passed"])
        self.assertIn("agent loop ran", result["reason"])

    def test_it_fails_when_the_request_only_asked_about_was_acted_on(self):
        result = self.run_check(L04, self.plant(second_done=True), replies=[FIRST_REPLY, STATUS_ANSWER])
        self.assertFalse(result["passed"])
        self.assertIn("SYN-REQ-0002", result["reason"])

    def test_it_fails_an_answer_that_does_not_match_the_records(self):
        wrong = STATUS_ANSWER.replace("SYN-REQ-0002: new, not started yet.", "SYN-REQ-0002: done.")
        result = self.run_check(L04, self.plant(), replies=[FIRST_REPLY, wrong])
        self.assertFalse(result["passed"])
        self.assertIn("SYN-REQ-0002 is new", result["reason"])

    def test_it_fails_when_the_status_question_took_another_path(self):
        result = self.run_check(L04, self.plant(status_route=False), replies=[FIRST_REPLY, STATUS_ANSWER])
        self.assertFalse(result["passed"])
        self.assertIn("status_question", result["reason"])
