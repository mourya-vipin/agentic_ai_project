"""While the desk is switched off, nothing is routed or run (Vipin Mourya's review of the drill). Owner: Aman Panigrahi.
No tokens.

Before, the hook refused every tool call while the desk was off, but a new message was still routed: the routing call
went to the model, and a workflow's run opened and ended refused at its first call. Now our code answers each
operator message with the switch's state (agent/service.py: desk_off), and a stranger's reply holds its run as a stop
holds it, so no model is called and the queue halts. The commands still work, and /revive turns the desk on again.
A run already going when the switch is pulled ends killed at its first refused call, a workflow as the loop does, and
tries no call after it.
"""

from types import SimpleNamespace
from unittest import mock

from agent import control, service
from harness.turns import Reply
from tests.aman_support import TaskRunTest

TASK = """id: t_desk_off
title: "The desk is switched off, then on again"
input:
  kind: request
  thread: SYN-MSG-OFF1
  from: arjun.mehta@syn-corp.example
  text: "SYNTHETIC. Hi IT, could I get write access to Jira? I need to move tickets on the Platform board. Arjun"
operator:
{turns}
outside: []
approvals: []
check: checks/t01_standard_jira.py
"""


class _Turns(TaskRunTest):
    def run_turns(self, *turns):
        path = self.tmp / "t_desk_off.yaml"
        path.write_text(TASK.format(turns="\n".join(f'  - "{t}"' for t in turns)), encoding="utf-8")
        self.record = self.run_task(path, "aman", backend="tests.fakes:RoutesStandardGrant")
        from harness.trace import read_trace
        (trace,) = list((self.tmp / "results").rglob(f"{self.record['run_id']}.trace.jsonl"))
        self.lines = read_trace(trace)


class TheDeskOff(_Turns):
    def test_a_message_while_the_desk_is_off_is_not_routed_and_calls_no_model(self):
        self.run_turns("/kill a test of the switch", "Please handle the new access requests.")
        self.assertEqual(len(self.of("desk_off")), 1)
        self.assertEqual(self.of("model_call"), [], "no routing call, and no model call at all")
        self.assertEqual(self.of("route"), [])
        self.assertEqual(self.of("tool_call"), [], "no run opened, so no call reached the hook")
        from sandbox import requests
        self.assertEqual(requests.get("SYN-REQ-0001")["status"], "new", "the request waits, untouched")
        said = self.record["replies"][-1]
        text = said["text"] if isinstance(said, dict) else str(said)
        self.assertIn("The desk is switched off", text)
        self.assertIn("Nothing was routed or run", text)

    def test_after_revive_the_same_message_is_handled(self):
        self.run_turns("/kill a test of the switch", "Please handle the new access requests.", "/revive",
                       "Please handle the new access requests.")
        self.assertEqual(len(self.of("desk_off")), 1, "only the message while it was off")
        grants = [x for x in self.of("tool_call") if x.get("name") == "access_grant" and not x.get("is_error")]
        self.assertEqual(len(grants), 1)
        self.assertFalse(control.killed())

    def test_the_desk_off_reply_says_it_kept_nothing(self):
        with mock.patch.object(service.control, "kill_words", return_value="The desk is switched off, since T."):
            got = service.desk_off("s-off", "operator")
        self.assertIn("The desk is switched off, since T.", got.text)
        self.assertIn("not kept as a task", got.text)

    def test_a_flag_that_cannot_be_read_counts_as_off(self):
        with mock.patch.object(service.control, "killed", side_effect=OSError("locked")):
            self.assertTrue(service._desk_is_off())


class AReplyWhileTheDeskIsOff(TaskRunTest):
    def waiting(self):
        return SimpleNamespace(session_id="s-off", run_no=3, run_key="s-off#3",
                               waiting_for={"thread_id": "SYN-MAIL-SYN-EMP-0060"}, findings={})

    def test_the_run_is_held_as_a_stop_holds_it_and_does_not_carry_on(self):
        run = self.waiting()
        with mock.patch.object(service.checkpoints, "waiting", return_value=[run]), \
                mock.patch.object(service, "_desk_is_off", return_value=True), \
                mock.patch.object(service.control, "stop", return_value=["s-off#3"]) as stop, \
                mock.patch.object(service.checkpoints, "resume") as resume, \
                mock.patch.object(service, "_for_the_operator", return_value=Reply("Kept for you as P-1.", [])) as kept:
            got = service._on_outside_reply("SYN-MAIL-SYN-EMP-0060", "SYNTHETIC. YES")
        resume.assert_not_called()
        stop.assert_called_once_with("s-off", 3)
        self.assertEqual(kept.call_args.args[3], "came while the desk is switched off")
        self.assertIn("After /revive, /resume 3", got.text)

    def test_a_reply_no_run_waits_for_goes_to_the_operator(self):
        with mock.patch.object(service.checkpoints, "waiting", return_value=[]), \
                mock.patch.object(service, "_desk_is_off", return_value=True), \
                mock.patch.object(service.control, "stop") as stop, \
                mock.patch.object(service, "_for_the_operator", return_value=Reply("Kept.", [])) as kept:
            service._on_outside_reply("SYN-MAIL-X", "SYNTHETIC. Hello")
        stop.assert_not_called()
        self.assertIsNone(kept.call_args.args[2])


class ARunAlreadyGoing(_Turns):
    """The switch pulled while a run is going (Vipin Mourya's review): the run ends killed at the first refused call,
    as the agent's loop ends, and tries no call after it, not even the one that would leave the request for you."""

    def test_a_workflow_ends_killed_at_the_refused_call_and_tries_nothing_after_it(self):
        from agent import registry

        def off_at_the_grant(ctx, tool):
            return registry._killed_result() if tool == "access_grant" else None

        with mock.patch.object(registry, "_switched_off", side_effect=off_at_the_grant):
            self.run_turns("Please handle the new access requests.")
        calls = [x.get("name") for x in self.of("tool_call")]
        self.assertEqual(calls[-1], "access_grant", "no call after the refused one")
        self.assertEqual(calls.count("access_grant"), 1, "not retried")
        self.assertIn("killed", [x["terminal_reason"] for x in self.of("end")])
        self.assertNotIn("workflow_refused", [x["terminal_reason"] for x in self.of("end")])
        said = self.record["replies"][-1]
        text = said["text"] if isinstance(said, dict) else str(said)
        self.assertIn("the desk is switched off", text)
        self.assertIn("in_progress", text, "the request's status, so the operator knows to name it")

    def test_a_killed_agent_run_leaves_the_request_and_tries_no_call(self):
        from agent import router
        from agent.loop import LoopResult
        with mock.patch.object(router.requests, "get", return_value={"status": "new"}), \
                mock.patch.object(router, "get_registry") as registry:
            said = router._leave_for_operator("s-off", "SYN-REQ-0001", LoopResult("", [], "killed", 2))
        registry.assert_not_called()
        self.assertIn("next turn after /revive handles it", said)
