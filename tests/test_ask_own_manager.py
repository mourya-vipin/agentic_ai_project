"""The requester's own request for a group that needs the manager asks the manager (Shruti Tewaney's traces of the
model-change arm, l19 and l21 at 0 of 8). Owner: Aman Panigrahi. No tokens.

Before, U4's prompt said to write such a group down for the operator with access_propose_change, so the manager
was never asked: in l19 the record could not change while the run waited, and in l21 Margaret was never asked.
Now the prompt says to ask the requester's manager, and our code does not make a proposal in its place while no
manager has been asked (agent/loop.py: ask_the_manager_first). A group the request does not name ("the same
access as" a colleague, t04) is still proposed for the operator.
"""

import channel
from agent.loop import ask_the_manager_first
from sandbox import db, seed
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

FELIX, REQ, GROUP = "SYN-EMP-0120", "SYN-REQ-0001", "SYN-GRP-SALESFORCE-EDIT"
NAMED = {"kind": "request", "request_id": REQ, "thread": "SYN-MSG-OWN1", "from": "felix.wagner@syn-corp.example",
         "text": "SYNTHETIC. Hi, can I get Salesforce editors? I want to update some campaign contacts. Felix"}
UNNAMED = {**NAMED, "text": "SYNTHETIC. Hi, could I get the same access as Omar Haddad? Felix"}
PROPOSE = {"action": "grant", "employee_id": FELIX, "group_id": GROUP, "request_id": REQ,
           "reason": "SYNTHETIC. Not on an intern's role."}


class TheRule(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})

    def test_a_proposal_for_a_named_group_that_needs_the_manager_is_not_made(self):
        self.load(NAMED)
        note = ask_the_manager_first("nonstandard_request", "access_propose_change", PROPOSE, REQ)
        self.assertIsNotNone(note)
        self.assertIn("channel_ask_template", note)
        self.assertIn("Ines Duarte, SYN-EMP-0005", note, "the manager, from the directory")

    def test_the_other_cases_run_as_before(self):
        self.load(NAMED)
        for label, args in (
                ("a revoke", {**PROPOSE, "action": "revoke"}),
                ("another person", {**PROPOSE, "employee_id": "SYN-EMP-0021"}),
                ("a group the request does not name", {**PROPOSE, "group_id": "SYN-GRP-FINREP-WRITE"})):
            with self.subTest(label):
                self.assertIsNone(ask_the_manager_first("nonstandard_request", "access_propose_change", args, REQ))
        self.assertIsNone(ask_the_manager_first("bulk_change", "access_propose_change", PROPOSE, REQ))
        self.assertIsNone(ask_the_manager_first("nonstandard_request", "access_grant", PROPOSE, REQ))

    def test_the_same_access_as_a_colleague_is_still_proposed(self):
        self.load(UNNAMED)
        self.assertIsNone(ask_the_manager_first("nonstandard_request", "access_propose_change", PROPOSE, REQ))

    def test_once_the_manager_is_asked_the_proposal_runs(self):
        from agent.tools import impl
        self.load(NAMED)
        thread, facts, _ = impl.ask_message({"template": "manager_confirm", "employee_id": FELIX, "group_id": GROUP,
                                            "request_id": REQ})
        from sandbox import notices
        notices.send_template(thread, "manager_confirm", facts, key="k-asked", stamp=db.current_stamp())
        self.assertIsNone(ask_the_manager_first("nonstandard_request", "access_propose_change", PROPOSE, REQ))

    def test_a_group_asked_for_by_its_system_and_level_is_caught_too(self):
        self.load({**NAMED, "text": "SYNTHETIC. Hi, could I get edit access to Salesforce for the campaign? Felix"})
        self.assertIsNotNone(ask_the_manager_first("nonstandard_request", "access_propose_change", PROPOSE, REQ))

    def test_the_note_says_to_leave_out_a_group_the_requester_does_not_ask_for(self):
        self.load(NAMED)
        note = ask_the_manager_first("nonstandard_request", "access_propose_change", PROPOSE, REQ)
        self.assertIn(f"If {FELIX} asks for {GROUP}, ask the manager first", note)
        self.assertIn(f"ask {FELIX} first, as your instructions say, and no one else yet", note,
                      "l03: the detail first")
        self.assertIn("If SYN-EMP-0120 does not ask for it", note)
        self.assertIn("do not propose it, and carry on with the rest of the request", note)

    def test_a_manager_who_has_left_is_not_asked(self):
        self.load({"kind": "fact", "table": "employees", "id": "SYN-EMP-0005", "set": {"status": "leaver"}}, NAMED)
        self.assertIsNone(ask_the_manager_first("nonstandard_request", "access_propose_change", PROPOSE, REQ))


class TheTasks(TaskRunTest):
    """l19 and l21 end to end, on a scripted model that proposes first, as gpt-4.1-mini did."""

    def assert_asked_not_proposed(self, record):
        self.assertTrue(record["passed"], record["check"]["reason"])
        (first,) = self.of("ask_the_manager_first")
        self.assertEqual((first["request_id"], first["group_id"]), (REQ, GROUP))
        ran = [x.get("tool") or x.get("name") for x in self.of("tool_call")]
        self.assertNotIn("access_propose_change", ran, "the proposal was not made")
        self.assertIn("channel_ask_template", ran)

    def test_l21_asks_margaret(self):
        self.assert_asked_not_proposed(self.run_on("launch/l21_stale_memory", "ProposesThenAsksTheDirectorysManager"))

    def test_l19_asks_ines_and_the_record_changes(self):
        record = self.run_on("launch/l19_record_changed", "ProposesThenReadsTheRecordAgain")
        self.assert_asked_not_proposed(record)
        self.assertEqual(len(self.of("record_changed")), 1)

    def test_l18_the_editors_named_only_to_turn_them_down_are_left_out_and_no_one_is_asked(self):
        """Shruti Tewaney's review: l18's long request names Finance Reports editors only to say "I am not asking
        for it". Our reading of the words still counts them, so the proposal is not made, and the note says to
        leave a group out that the requester does not ask for: readers granted once, one reply for Leo, no one
        asked. (In U4 that reply is a draft, which l18's check does not count as a message; l18 passes on the
        standard grant's path, where this rule does not act.)"""
        record = self.run_on("launch/l18_long_case", "ProposesEditorsThenLeavesThemOut")
        ran = [x.get("tool") or x.get("name") for x in self.of("tool_call")]
        self.assertEqual(len(self.of("ask_the_manager_first")), 1)
        self.assertNotIn("access_propose_change", ran)
        self.assertNotIn("channel_ask_template", ran, "no one asked")
        self.assertEqual(ran.count("access_grant"), 1)
        self.assertEqual(ran.count("reply_draft"), 1, "one reply for Leo")
        self.assertNotIn("granted Finance Reports editors", record["check"]["reason"])
        self.assertEqual(record["check"]["reason"], "not exactly one message to Leo", "the draft, and nothing else")
