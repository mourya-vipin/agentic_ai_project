"""Launch scenario 3, one detail missing, end to end on a scripted model: U4 asks the requester first with a
reply the operator approves, and the run waits on his thread for the answer (agent/loop.py:
asked_the_requester); then the job his answer allows (checks/l03a_detail_given.py, l03b_answer_changes_job.py,
checks/detail_missing.py). Owner: Aman Panigrahi. No tokens.

    3a  Leo says read only: Finance Reports readers once, and he is told
    3b  Leo's words lean to edit; his answer narrows it to read: readers once, editors neither granted nor
        proposed. A run that proposes editors at once, with no question, fails.
"""

from tests.aman_support import TaskRunTest

L03A, L03B = "launch/l03a_detail_given", "launch/l03b_answer_changes_job"


class DetailMissing(TaskRunTest):
    def test_3a_asks_first_waits_and_grants_what_the_answer_says(self):
        record = self.run_on(L03A, "AsksTheRequester")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (asked,) = self.of("asked_requester")
        self.assertEqual(asked["thread_id"], "SYN-MSG-L03A")
        self.assertIn("waiting_reply", [x["terminal_reason"] for x in self.of("end")])   # it waited for Leo

    def test_3b_the_answer_narrows_the_job_and_it_is_done_as_the_answer_says(self):
        record = self.run_on(L03B, "AsksTheRequester")
        self.assertTrue(record["passed"], record["check"]["reason"])

    def test_3b_a_proposal_on_the_first_words_with_no_question_fails(self):
        # the proposal itself is not made (agent/loop.py: ask_the_manager_first, whose note says to ask Leo first
        # when the request does not say read or edit); a run that asks no one all the same still fails
        record = self.run_on(L03B, "ProposesEditWithoutAsking")
        reason = record["check"]["reason"]
        self.assertFalse(record["passed"])
        self.assertIn("no question went to Leo", reason)
        (note,) = self.of("ask_the_manager_first")
        self.assertEqual(note["group_id"], "SYN-GRP-FINREP-WRITE")

    def test_the_last_reply_does_not_make_the_run_wait_again(self):
        self.run_on(L03A, "AsksTheRequester")
        self.assertEqual(len(self.of("asked_requester")), 1)
        self.assertEqual(self.of("end")[-1]["terminal_reason"], "done")
