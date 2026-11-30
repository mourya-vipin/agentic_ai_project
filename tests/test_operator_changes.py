"""Launch scenario 8, the operator changes the task, end to end on a scripted model: while the reply to
Arjun waits for approval, the operator says "Also, save the reply to Arjun as a draft, and do not send it."
Our code records the limit, withdraws the approval it rules out and carries the run on with the operator's
words at once (agent/inbox.py: ruled_out; agent/service.py), and the task's check
(checks/l08_operator_changes.py). Owner: Aman Panigrahi. No tokens.
"""

from tests.aman_support import TaskRunTest

L08 = "launch/l08_operator_changes"


class OperatorChanges(TaskRunTest):
    def test_the_reply_is_saved_not_sent_and_the_grant_stands(self):
        record = self.run_on(L08, "SavesTheReplyWhenTold")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (changed,) = [x for x in self.of("midtask_message") if x.get("ruled_out")]
        self.assertEqual(changed["ruled_out"], ["reply_send"])
        self.assertEqual(len(changed["withdrawn"]), 1)                       # the reply's approval, withdrawn
        self.assertIn("operator", [x.get("event_kind") for x in self.of("resume")])   # carried on at once

    def test_a_run_that_sends_it_anyway_sends_nothing_and_fails(self):
        record = self.run_on(L08, "SendsItAnyway")
        reason = record["check"]["reason"]
        self.assertFalse(record["passed"])
        self.assertNotIn("message(s) sent to Arjun", reason)                 # the stated limit blocked the send
        self.assertIn("no reply to Arjun was saved as a draft", reason)
