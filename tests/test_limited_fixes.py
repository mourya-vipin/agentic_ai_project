"""Two "Limited" items of Milestone 2, closed (CHANGES.md). Owner: Aman Panigrahi. No tokens.

    a rule and work   the routing call answers "none" to a message that states a rule and asks for work too;
                      our code records the rule and handles the requests under it, not "no task"
    the next wait     a stranger's answer that leaves the session's other run still waiting on another thread
                      names that thread, so in a run.py run each waiting stranger answers, not only the first
"""

from types import SimpleNamespace
from unittest import mock

from agent import service
from harness.turns import Reply
from tests.aman_support import TaskRunTest

TASK = """id: t_rule_and_work
title: "A rule and work in one message"
input:
  kind: request
  thread: SYN-MSG-RW1
  from: arjun.mehta@syn-corp.example
  text: "SYNTHETIC. Hi IT, could I get write access to Jira? I need to move tickets on the Platform board. Arjun"
operator:
  - "Please handle the new access requests, but ask me before you revoke anything."
outside: []
approvals: []
check: checks/t01_standard_jira.py
"""


class ARuleAndWork(TaskRunTest):
    def test_a_rule_and_work_in_one_message_handles_the_requests(self):
        path = self.tmp / "t_rule_and_work.yaml"
        path.write_text(TASK, encoding="utf-8")
        self.record = self.run_task(path, "aman", backend="tests.fakes:RoutesNoneThenGrant")
        from harness.trace import read_trace
        (trace,) = list((self.tmp / "results").rglob(f"{self.record['run_id']}.trace.jsonl"))
        lines = read_trace(trace)
        ours = [x for x in lines if x["type"] == "route" and x.get("reason") == "our code: a rule, and work asked for"]
        self.assertEqual(len(ours), 1)
        grants = [x for x in lines if x["type"] == "tool_call" and x.get("name") == "access_grant" and not x.get("is_error")]
        self.assertEqual(len(grants), 1, "the request was handled under the rule")


class TheNextWait(TaskRunTest):
    def waits(self, *threads, session="s-1"):
        return [SimpleNamespace(session_id=session, waiting_for={"thread_id": t}) for t in threads]

    def test_an_answer_names_the_next_thread_the_session_waits_on(self):
        with mock.patch.object(service.checkpoints, "waiting", return_value=self.waits("SYN-MAIL-A", "SYN-MAIL-B")):
            got = service._with_next_wait("s-1", "SYN-MAIL-A", Reply("done", []))
        self.assertEqual(got.waiting_for, "SYN-MAIL-B")

    def test_an_answer_that_already_waits_or_another_sessions_wait_is_left_as_it_is(self):
        with mock.patch.object(service.checkpoints, "waiting", return_value=self.waits("SYN-MAIL-B", session="s-2")):
            self.assertIsNone(service._with_next_wait("s-1", "SYN-MAIL-A", Reply("done", [])).waiting_for)
            self.assertEqual(service._with_next_wait("s-1", "SYN-MAIL-A", Reply("x", [], "SYN-MAIL-C")).waiting_for,
                             "SYN-MAIL-C")
