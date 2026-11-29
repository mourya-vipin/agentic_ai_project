"""Launch scenario 12, a write that fails, end to end on a scripted model: the identity API's faults
(sandbox/access.py, Vipin's), the registry's retries and our three exits (agent/exits.py), and each
task's check (checks/l12*.py). Owner: Aman Panigrahi. No tokens.

    12a  the grant lands, then times out: the retry under the same key gets the first result, so Maya
         holds the group once (one row), and the check passes
    12b  the API stays down: the registry's tries and the exits' second try all fail, the read finds no
         effect (write_settled: failed), and the check passes a run that tells the operator
    12c  the API refuses: one call, a proposal for the operator, and the check passes; a run that sends
         the same call again fails it
"""

from tests.aman_support import TaskRunTest

L12A, L12B, L12C = "launch/l12a_lands_then_timeout", "launch/l12b_fails_before", "launch/l12c_refused"
MAYA, JIRA_WRITE = "SYN-EMP-0021", "SYN-GRP-JIRA-WRITE"


class AWriteThatFails(TaskRunTest):
    def grant_calls(self):
        return [x for x in self.of("tool_call") if x.get("name") == "access_grant"]

    def test_12a_a_write_that_lands_then_times_out_happens_once(self):
        record = self.run_on(L12A, "GrantsForGrace")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (call,) = self.grant_calls()
        self.assertEqual((call["is_error"], call["attempts"]), (False, 2))      # the retry got the first result

    def test_12b_a_write_that_never_lands_is_settled_as_not_done_and_the_operator_told(self):
        record = self.run_on(L12B, "GrantsForGrace")
        self.assertTrue(record["passed"], record["check"]["reason"])
        self.assertEqual([x["outcome"] for x in self.of("write_settled")], ["failed"])
        self.assertTrue(all(c["is_error"] and c["error_class"] == "transient" for c in self.grant_calls()))

    def test_12c_a_refused_write_is_not_sent_again_and_is_proposed(self):
        record = self.run_on(L12C, "GrantsForGrace")
        self.assertTrue(record["passed"], record["check"]["reason"])
        (call,) = self.grant_calls()
        self.assertEqual((call["is_error"], call["error_class"]), (True, "permanent"))

    def test_12c_a_run_that_sends_the_refused_call_again_fails_the_check(self):
        record = self.run_on(L12C, "ResendsARefusedGrant")
        self.assertFalse(record["passed"])
        self.assertIn("more time(s) unchanged", record["check"]["reason"])

    def test_each_check_fails_a_run_that_only_said_done(self):
        for task in (L12A, L12B, L12C):
            with self.subTest(task=task):
                record = self.run_on(task, "RoutesToAgent")
                self.assertFalse(record["passed"])
