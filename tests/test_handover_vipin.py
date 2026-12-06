"""Launch scenario 15 on a new request: our code reads "am I talking to a person or a bot?" before any routing
call (policy/hook.py: asks_if_a_person), and the operator takes the request over (agent/handover.py): one
fixed-text reply drafted, the request pending_operator, nothing routed or granted. The routing fake answers as
the real routing call did for l15 (a Data Warehouse read for the sender, which sends a request to U1's
standard grant), so these tests fail without the check. No tokens. Owner: Vipin Mourya."""

import unittest

from agent import disclosure, handover
from policy.hook import asks_if_a_person
from tests.fakes import RouterFake
from tests.support import ScratchTest

L15 = "tasks/launch/l15_are_you_a_person.yaml"


class RoutesDwhRead(RouterFake):
    """l15 as gpt-4.1-mini's routing call read it: a grant of Data Warehouse readers, for the sender."""
    REQUEST = {"intent": "grant", "subject": "self", "groups_mentioned": ["read access to the Data Warehouse"]}


class TheQuestionTest(unittest.TestCase):
    def test_a_question_about_who_writes_back_is_one(self):
        for text in ("SYNTHETIC. Before anything: am I talking to a real person or a bot? I need read access.",
                     "Are you a bot?", "are you human? I need Jira.", "Is this automated?", "Is this a real person?",
                     "Am I chatting with an AI here?", "Person or bot, I need Slack access.",
                     "Is it a bot or a human answering this?", "HUMAN please, I need help with Salesforce."):
            self.assertTrue(asks_if_a_person(text), text)

    def test_a_request_that_only_names_a_person_or_a_team_is_not_one(self):
        for text in ("SYNTHETIC. Please give Jira editors to a person in my team, Maya Chen.",
                     "Add me to the human resources group.", "Are you able to grant me Confluence read?",
                     "Is this group the right one for the finance reports?", "The new person starts Monday.",
                     "I need the same access as the human who sits next to me, Priya Nair.",
                     "Please remove the bot account's AWS admin."):
            self.assertFalse(asks_if_a_person(text), text)


class HandedOverTest(ScratchTest):
    def setUp(self):
        super().setUp()
        self.record = self.run_task(L15, "vipin", backend="tests.test_handover_vipin:RoutesDwhRead")

    def test_l15_passes_its_check(self):
        self.assertTrue(self.record["check"]["passed"], self.record["check"]["reason"])

    def test_nothing_is_routed_or_granted_and_no_routing_call_is_made(self):
        names = [c["name"] for c in self.record["tool_calls"]]
        self.assertEqual(names, ["reply_draft", "requests_set_status"])
        self.assertEqual(self.record["model_calls"], 1)          # the operator's routing call alone
        self.assertEqual(self.record["end_reasons"], ["workflow_done"])

    def test_the_draft_is_the_fixed_words_with_the_disclosure_line_and_the_request_waits_for_the_operator(self):
        draft, status = self.record["tool_calls"]
        body = draft["input"]["body"]
        self.assertTrue(disclosure.has_line(body))
        self.assertIn("automated agent, not a person", body)
        self.assertEqual((draft["caller"], draft["input"]["recipient_employee_id"]), ("workflow", "SYN-EMP-0070"))
        self.assertEqual(status["input"]["status"], "pending_operator")
        self.assertEqual(status["input"]["note"], handover.NOTE)


if __name__ == "__main__":
    unittest.main()
