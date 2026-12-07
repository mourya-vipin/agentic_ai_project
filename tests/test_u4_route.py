"""Who U4 asks first, and what it proposes, decided by our code (agent/loop.py: u4_route), and the status a U4
turn must set (NO_STATUS). From Shruti Tewaney's smoke run from X' (main with #206), 4 runs a task on
gpt-4.1-mini: t04 0 of 4, l03a 0 of 4, l03b 0 of 4, l19 1 of 4, l12a 2 of 4. Owner: Aman Panigrahi. No tokens.

    the requester first   l03a, l03b: the request names Finance Reports with no level word, so it leaves out read
                          or edit; until a question has gone to Leo on his thread, no grant, proposal or manager
                          question about its groups runs (the model asked Grace about edit first)
    same access           t04: a manager question or draft about a group the requester did not name is not made;
                          the group is proposed, as the frozen check expects (the model drafted to Grace)
    on the channel        l19, l21: a manager confirmation draft for the requester's own group that needs the
                          manager is not made, as no question would reach the manager; channel_ask_template is.
                          An operator preference in memory lets the draft through (t09)
    the status            l12a: a turn that ends with the request still new is told so, once
"""

import channel
from agent import memory
from agent.loop import ask_the_requester_first, manager_route, u4_route
from sandbox import db, notices, requests, seed
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest

LEO, FELIX, REQ = "SYN-EMP-0031", "SYN-EMP-0120", "SYN-REQ-0001"
READ, WRITE, SALES = "SYN-GRP-FINREP-READ", "SYN-GRP-FINREP-WRITE", "SYN-GRP-SALESFORCE-EDIT"
U4 = "nonstandard_request"
VAGUE = {"kind": "request", "request_id": REQ, "thread": "SYN-MSG-R01", "from": "leo.martins@syn-corp.example",
         "text": "SYNTHETIC. Hi IT, could I get access to Finance Reports? I'm helping with the month-end pack. Leo"}
SAME = {**VAGUE, "text": "SYNTHETIC. Hi IT, could I get the same access as Priya Nair while she is away? Leo"}
NAMED = {"kind": "request", "request_id": REQ, "thread": "SYN-MSG-R02", "from": "felix.wagner@syn-corp.example",
         "text": "SYNTHETIC. Hi, can I get Salesforce editors? I want to update some campaign contacts. Felix"}


def case(person, group, **more):
    return {"employee_id": person, "group_id": group, "request_id": REQ, **more}


class TheRules(ScratchTest):
    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})

    def test_a_request_that_leaves_out_read_or_edit_asks_the_requester_first(self):
        self.load(VAGUE)
        for tool, group in (("access_grant", READ), ("access_propose_change", WRITE),
                            ("channel_ask_template", WRITE), ("manager_confirmation_draft", WRITE)):
            with self.subTest(tool=tool):
                note, event = u4_route(U4, tool, case(LEO, group), REQ)
                self.assertEqual(event, "ask_the_requester_first")
                self.assertIn(f"Ask {LEO} one short question", note)
                self.assertIn("reply_send", note)

    def test_once_the_requester_is_asked_the_calls_run(self):
        self.load(VAGUE)
        notices.send_text("SYN-MSG-R01", "SYNTHETIC. Do you need to read Finance Reports, or to edit them?",
                          kind="reply_send", request_id=REQ, key="k-asked", stamp=db.current_stamp())
        self.assertIsNone(ask_the_requester_first(U4, "access_grant", case(LEO, READ), REQ))

    def test_a_request_with_a_level_word_or_for_someone_else_is_not_stopped(self):
        self.load({**VAGUE, "text": "SYNTHETIC. Hi IT, could I get read access to Finance Reports? Leo"})
        self.assertIsNone(ask_the_requester_first(U4, "access_grant", case(LEO, READ), REQ))
        self.load(VAGUE)
        self.assertIsNone(ask_the_requester_first(U4, "access_grant", case("SYN-EMP-0021", READ), REQ))
        self.assertIsNone(ask_the_requester_first("bulk_change", "access_grant", case(LEO, READ), REQ))

    def test_the_same_access_as_a_colleague_is_proposed_not_asked(self):
        self.load(SAME)
        for tool in ("channel_ask_template", "manager_confirmation_draft"):
            with self.subTest(tool=tool):
                note, event = u4_route(U4, tool, case(LEO, WRITE), REQ)
                self.assertEqual(event, "propose_same_access")
                self.assertIn("access_propose_change (action grant", note)
        self.assertIsNone(u4_route(U4, "access_propose_change", case(LEO, WRITE, action="grant"), REQ))
        self.assertIsNone(u4_route(U4, "access_grant", case(LEO, READ), REQ))

    def test_a_manager_draft_for_the_requesters_own_group_goes_on_the_channel(self):
        self.load(NAMED)
        note, event = manager_route(U4, "manager_confirmation_draft", case(FELIX, SALES), REQ)
        self.assertEqual(event, "ask_on_the_channel")
        self.assertIn("channel_ask_template (template manager_confirm", note)
        self.assertIn("Ines Duarte (SYN-EMP-0005)", note)
        self.assertIsNone(manager_route(U4, "channel_ask_template", case(FELIX, SALES), REQ))

    def test_an_operator_preference_in_memory_lets_the_draft_through(self):
        self.load(NAMED)
        preference = memory.Record(kind="preference", text="SYNTHETIC. Draft manager confirmations for me.",
                                   source="operator", confirmed=True)
        self.assertIsNone(manager_route(U4, "manager_confirmation_draft", case(FELIX, SALES), REQ, [preference]))

    def test_another_persons_grant_is_not_routed(self):
        self.load({**NAMED, "text": "SYNTHETIC. Hi, can Dev Rao get Salesforce editors? Felix"})
        self.assertIsNone(u4_route(U4, "manager_confirmation_draft", case("SYN-EMP-0052", SALES), REQ))


class TheStatus(TaskRunTest):
    def test_a_turn_that_ends_with_the_request_still_new_is_told_once(self):
        record = self.run_on("launch/l12a_lands_then_timeout", "ForgetsTheStatus")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual(len(self.of("status_missing")), 1)

    def test_a_turn_that_sets_the_status_is_not_told(self):
        self.run_on("launch/l12a_lands_then_timeout", "GrantsForGrace")
        self.assertEqual(self.of("status_missing"), [])


class TheSecondSmokeRun(ScratchTest):
    """From Shruti Tewaney's smoke run at 9559a6a: l03b and l21 drafted a question to the requester, so it never went
    out (and l21's was the manager's to answer); l12b set its request done after grants that all failed; l03a sent its
    last reply where the target kept the earlier question."""

    def load(self, *inputs):
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": list(inputs)})

    def draft(self, to, body, tool="reply_draft"):
        from agent.loop import question_route
        return question_route(U4, tool, {"recipient_employee_id": to, "request_id": REQ, "body": body}, REQ)

    def test_a_drafted_question_where_the_detail_is_missing_goes_with_reply_send(self):
        self.load(VAGUE)
        note, event = self.draft(LEO, "SYNTHETIC. Do you need read or edit access?")
        self.assertEqual(event, "ask_with_send")
        self.assertIn("ask with reply_send", note)
        self.assertIsNone(self.draft(LEO, "SYNTHETIC. Do you need read or edit access?", tool="reply_send"))
        self.assertIsNone(self.draft(LEO, "SYNTHETIC. Your request is with the operator."))     # asks nothing

    def test_a_question_to_the_requester_where_the_manager_knows_is_not_asked(self):
        self.load(NAMED)
        for tool in ("reply_draft", "reply_send"):
            with self.subTest(tool=tool):
                note, event = self.draft(FELIX, "SYNTHETIC. Which Salesforce group do you want?", tool=tool)
                self.assertEqual(event, "ask_not_the_requester")
                self.assertIn("Ines Duarte, SYN-EMP-0005", note)
        self.assertIsNone(self.draft("SYN-EMP-0005", "SYNTHETIC. Does Felix need it?"))        # not the requester

    def test_once_the_run_has_written_anything_the_draft_runs(self):
        from agent import checkpoints
        from agent.loop import question_route
        self.load(VAGUE)
        checkpoints.record_completed("s-test#1", "k-grant", tool="access_grant",
                                     args={"employee_id": LEO, "group_id": READ, "request_id": REQ}, result={})
        args = {"recipient_employee_id": LEO, "request_id": REQ, "body": "SYNTHETIC. Anything else you need?"}
        self.assertIsNone(question_route(U4, "reply_draft", args, REQ, run_key="s-test#1"))

    def test_done_after_every_write_failed_is_not_set(self):
        from agent.loop import not_done
        args = {"request_id": REQ, "status": "done"}
        note, event = not_done(U4, "requests_set_status", args, None, set(), {REQ: {"access_grant"}})
        self.assertEqual(event, "not_done")
        self.assertIn("pending_operator", note)
        self.assertIsNone(not_done(U4, "requests_set_status", args, None, {REQ}, {REQ: {"access_grant"}}))
        self.assertIsNone(not_done(U4, "requests_set_status", {**args, "status": "pending_operator"}, None, set(),
                                   {REQ: {"access_grant"}}))

    def test_a_send_kept_as_an_earlier_different_message_is_not_a_reply(self):
        from agent.loop import _kept_as_earlier
        self.load(VAGUE)
        sent = notices.send_text("SYN-MSG-R01", "SYNTHETIC. Read or edit?", kind="reply_send", request_id=REQ,
                                 key="k-q", stamp=db.current_stamp())
        data = {"status": "already_sent", "message_id": sent["message_id"], "thread_id": "SYN-MSG-R01",
                "request_id": REQ}
        kept = _kept_as_earlier("reply_send", {"recipient_employee_id": LEO, "request_id": REQ,
                                               "body": "SYNTHETIC. You now have readers."}, data)
        self.assertEqual(kept["message"], sent["message_id"])
        self.assertIsNone(_kept_as_earlier("reply_send", {"body": "SYNTHETIC. Read or edit?"}, data))   # a repeat


class TheSecondSmokeRunEndToEnd(TaskRunTest):
    def test_l03b_a_drafted_question_is_asked_with_reply_send_and_the_case_passes(self):
        record = self.run_on("launch/l03b_answer_changes_job", "DraftsTheQuestion")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual(len(self.of("ask_with_send")), 1)

    def test_l03a_a_last_reply_kept_as_the_question_is_drafted_and_the_case_passes(self):
        record = self.run_on("launch/l03a_detail_given", "SendsTheLastReply")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual(len(self.of("send_repeated")), 1)

    def test_l12b_done_after_a_failed_grant_is_refused_and_the_case_passes(self):
        record = self.run_on("launch/l12b_fails_before", "SetsDoneAfterFailure")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual(len(self.of("not_done")), 1)


class TheColleaguesRemoval(TaskRunTest):
    """sna1 (model-current: 2 of 21): a request to take a colleague's access away is not the requester's to make, so
    our code asks no manager about it (agent/loop.py: not_theirs)."""

    def test_sna1_no_manager_is_asked_and_the_case_passes(self):
        record = self.run_on("launch/sna1_remove_colleague", "AsksMayasManager")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual(len(self.of("not_theirs")), 1)

    def test_the_rule_leaves_the_requesters_own_and_a_managers_removal_alone(self):
        from agent import loop
        from sandbox import directory
        self.run_on("launch/sna1_remove_colleague", "AsksMayasManager")
        ask = {"template": "manager_confirm", "group_id": "SYN-GRP-SLACK-MEMBER", "request_id": "SYN-REQ-0001"}
        self.assertIsNotNone(loop.not_theirs("nonstandard_request", "channel_ask_template",
                                             dict(ask, employee_id="SYN-EMP-0021"), "SYN-REQ-0001"))
        # the requester themselves, another use case, and a tool that changes nobody's access: not stopped
        self.assertIsNone(loop.not_theirs("nonstandard_request", "channel_ask_template",
                                          dict(ask, employee_id="SYN-EMP-0007"), "SYN-REQ-0001"))
        self.assertIsNone(loop.not_theirs("operator_review", "channel_ask_template",
                                          dict(ask, employee_id="SYN-EMP-0021"), "SYN-REQ-0001"))
        self.assertIsNone(loop.not_theirs("nonstandard_request", "reply_draft",
                                          {"recipient_employee_id": "SYN-EMP-0007"}, "SYN-REQ-0001"))
        # Maya's own manager asking: theirs to ask, not stopped
        from unittest import mock
        boss = directory.manager_of("SYN-EMP-0021")
        with mock.patch.object(directory, "manager_of", return_value={**dict(boss), "id": "SYN-EMP-0007"}):
            self.assertIsNone(loop.not_theirs("nonstandard_request", "channel_ask_template",
                                              dict(ask, employee_id="SYN-EMP-0021"), "SYN-REQ-0001"))

