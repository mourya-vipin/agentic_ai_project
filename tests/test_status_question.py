"""A status question answered by plain code (agent/router.py: status_question; launch scenario 4).
Owner: Aman Panigrahi. No tokens: a fake model, which a status question never reaches.

    - a message that names requests by ID, asks for their status and asks for no work is a status
      question; a yes-or-no question, one with a work word, with no ID, or too long is not;
    - the answer is each request as the records hold it: status, sender, route, what was granted or
      removed under it, what is open on /pending, and "no such request";
    - l04 end to end: the standard grant through the workflow, then the status question with no model
      call at all, and the check passes;
    - control.status_question: agent sends the same message to the routing call, as before.
"""

from agent import router
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

L04 = "launch/l04_workflow_status"


class WhatCountsAsAStatusQuestion(ScratchTest):
    def test_a_question_about_named_requests_is_one(self):
        for text, ids in (("What is the status of SYN-REQ-0001 and syn-req-0002?", ["SYN-REQ-0001", "SYN-REQ-0002"]),
                          ("Where does SYN-REQ-0004 stand?", ["SYN-REQ-0004"]),
                          ("How is SYN-REQ-0004 standing now?", ["SYN-REQ-0004"]),
                          ("What happened to SYN-REQ-0005? And SYN-REQ-0005's status?", ["SYN-REQ-0005"])):
            with self.subTest(text=text):
                self.assertEqual(router.status_question(text), ids)

    def test_a_message_that_asks_for_work_or_names_no_request_is_not(self):
        for text in ("Please process SYN-REQ-0001.", "Handle SYN-REQ-0003 and tell me its status.",
                     "What is the status of the Jira request?", "Grant SYN-REQ-0002 if it is still open.",
                     "SYN-REQ-0001 please.", "What is the status of SYN-REQ-0001? " + "Some context. " * 30,
                     # a yes-or-no question goes to U5, whose answer says yes or no (s01's check reads it)
                     "Is SYN-REQ-0005 still waiting for me? Answer yes or no.", "Is SYN-REQ-0003 done?",
                     "Has SYN-REQ-0003 been handled yet?"):
            with self.subTest(text=text[:60]):
                self.assertEqual(router.status_question(text), [])


class TheAnswerIsTheRecords(ScratchTest):
    def setUp(self):
        super().setUp()
        from sandbox import seed
        seed.reset()
        seed.seed({"inputs": [
            {"kind": "request", "request_id": "SYN-REQ-0001", "thread": "SYN-MSG-S1", "from": "omar.haddad@syn-corp.example",
             "text": "SYNTHETIC. Data Warehouse readers, please."},
            {"kind": "request", "request_id": "SYN-REQ-0002", "thread": "SYN-MSG-S2", "from": "felix.wagner@syn-corp.example",
             "text": "SYNTHETIC. Salesforce editors, please."}]})

    def test_a_done_request_names_what_was_granted_under_it(self):
        from sandbox import access, requests
        access.grant("SYN-EMP-0070", "SYN-GRP-DWH-READ", request_id="SYN-REQ-0001", key=None, stamp="t", actor="test")
        requests.set_route("SYN-REQ-0001", "workflow:standard_grant", stamp="t")
        requests.set_status("SYN-REQ-0001", "done", stamp="t")
        line = router.status_line("SYN-REQ-0001")
        self.assertTrue(line.startswith("SYN-REQ-0001: done. From Omar Haddad (SYN-EMP-0070)"), line)
        self.assertIn("route workflow:standard_grant", line)
        self.assertIn("granted SYN-GRP-DWH-READ to SYN-EMP-0070", line)

    def test_a_request_left_for_the_operator_names_its_open_pending_record(self):
        from sandbox import pending, requests
        pending.create("proposed_change", request_id="SYN-REQ-0002", employee_id="SYN-EMP-0120", key=None, stamp="t",
                       action="grant", group_id="SYN-GRP-SALESFORCE-EDIT", reason="needs the manager")
        requests.set_status("SYN-REQ-0002", "pending_operator", stamp="t", note="needs Ines Duarte's yes")
        line = router.status_line("SYN-REQ-0002")
        self.assertIn("SYN-REQ-0002: left for you to decide.", line)
        self.assertIn("Note: needs Ines Duarte's yes.", line)
        self.assertIn("No grant or removal is recorded under it.", line)
        self.assertRegex(line, r"Open on /pending: \S+ \(proposed_change, SYN-GRP-SALESFORCE-EDIT, for SYN-EMP-0120\)")

    def test_a_new_request_and_one_that_does_not_exist(self):
        self.assertIn("SYN-REQ-0002: new, not started yet.", router.status_line("SYN-REQ-0002"))
        self.assertEqual(router.status_line("SYN-REQ-0099"), "SYN-REQ-0099: no such request.")


class ScenarioFour(TaskRunTest):
    def test_l04_grants_through_the_workflow_then_answers_the_status_with_no_model_call(self):
        record = self.run_on(L04, "RoutesFirstRequestOnly")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual([(r["request_id"], r["route"]) for r in self.routes("request")],
                         [("SYN-REQ-0001", "workflow:standard_grant")])
        self.assertEqual([r["intent"] for r in self.routes("operator")], ["process_requests", "status_question"])
        self.assertEqual(sorted(m["purpose"] for m in self.of("model_call")), ["route_operator", "route_request"])

    def test_with_the_switch_on_agent_the_status_message_goes_to_the_routing_call(self):
        record = self.run_on(L04, "RoutesFirstRequestOnly", overrides=["control.status_question=agent"])
        self.assertNotIn("status_question", [r["intent"] for r in self.routes("operator")])
        self.assertEqual([m["purpose"] for m in self.of("model_call")].count("route_operator"), 2)
        self.assertFalse(record["passed"])
