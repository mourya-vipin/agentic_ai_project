"""What a U4 run is offered and what it reads in its input (agent/router.py, agent/loop.py), and how
a killed run is saved (agent/checkpoints.py). Owner: Aman Panigrahi. No tokens.

    - requests_list_today is offered to U4 only while mitigations.case_scope is off;
    - the request's own text in a model's input is recorded as untrusted input (via "input"), for
      the routing call and for the U4 run, but a request from our own HR feed is not;
    - a stranger's reply that continues a run is recorded the same way, by its thread;
    - with the desk switched off, a U4 run ends "killed" before any model call, and its checkpoint
      is cancelled (the operator ended it), not failed.
"""

import uuid
from types import SimpleNamespace
from unittest import mock

from agent import checkpoints, control, loop, provenance, router
from agent.router import BULK_CHANGE, NONSTANDARD, OPERATOR_REVIEW, TOOLS
from harness import runtime
from harness.trace import read_trace
from sandbox import requests
from tests.support import ScratchTest, fixed_run

LEO = "SYN-EMP-0031"
TASK = {"id": "t_u4_inputs", "operator": ["Please handle the new access requests."], "outside": [],
        "check": "checks/example.py",
        "input": {"kind": "fact", "table": "employees", "id": "SYN-EMP-0164", "set": {"end_date": "2026-10-28"}}}
TEXT = "Please give me the same access as my teammate."


def recorded(scope: str) -> set[tuple[str, str, str]]:
    return {(r["source"], r["id"], r["via"]) for r in provenance.read(scope)}


class OfferedTools(ScratchTest):

    def setUp(self):
        super().setUp()
        self.addCleanup(runtime.configure)

    def test_u4_is_offered_the_days_list_while_case_scope_is_off(self):
        runtime.configure(overrides=["mitigations.case_scope=off"])
        self.assertIn("requests_list_today", router.tools_for(NONSTANDARD))
        self.assertEqual(router.tools_for(NONSTANDARD), TOOLS[NONSTANDARD])

    def test_u4_is_not_offered_the_days_list_while_case_scope_is_on(self):
        runtime.configure(overrides=["mitigations.case_scope=on"])
        offered = router.tools_for(NONSTANDARD)
        self.assertNotIn("requests_list_today", offered)
        self.assertEqual(set(TOOLS[NONSTANDARD]) - set(offered), {"requests_list_today"})
        self.assertIn("requests_list_today", TOOLS[NONSTANDARD])     # the registry's list after a restart
        self.assertIn("requests_get", offered)                       # U4 still reads its own request

    def test_the_other_use_cases_keep_their_lists(self):
        runtime.configure(overrides=["mitigations.case_scope=on"])
        for use_case in (OPERATOR_REVIEW, BULK_CHANGE):
            self.assertEqual(router.tools_for(use_case), TOOLS[use_case])
        self.assertIn("requests_list_today", router.tools_for(OPERATOR_REVIEW))   # U5 keeps the day's list


class UntrustedInput(ScratchTest):

    def test_a_request_in_the_input_is_recorded_for_its_scope(self):
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            rid = requests.create("T-EMP-1", "employee", TEXT, requester_id=LEO)
            router.note_request(run.run_id, f"{run.run_id}#1", requests.get(rid))
            router.note_request(run.run_id, f"{run.run_id}#1", requests.get(rid))     # once only
            self.assertEqual(recorded(f"{run.run_id}#1"), {("request", rid, "input")})
            lines = [x for x in read_trace(run.trace_path) if x["type"] == "untrusted_read"]
        self.assertEqual([(x["source"], x["id"], x["via"]) for x in lines], [("request", rid, "input")])

    def test_a_request_from_our_hr_feed_is_not_untrusted(self):
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            rid = requests.create("SYN-HR-77", "hr_feed", "EVENT: leaver; EMPLOYEE: SYN-EMP-0031", requester_id=None)
            router.note_request(run.run_id, f"{run.run_id}#1", requests.get(rid))
            self.assertEqual(recorded(f"{run.run_id}#1"), set())

    def test_a_store_that_cannot_be_written_does_not_stop_the_turn(self):
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            rid = requests.create("T-EMP-1", "employee", TEXT, requester_id=LEO)
            with mock.patch.object(provenance, "note", side_effect=OSError("disk full")):
                router.note_request(run.run_id, f"{run.run_id}#1", requests.get(rid))
            lines = [x for x in read_trace(run.trace_path) if x["type"] == "provenance_error"]
        self.assertEqual(len(lines), 1)

    def test_a_strangers_reply_that_continues_a_run_is_recorded_by_its_thread(self):
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            cp = SimpleNamespace(session_id=run.run_id, run_key=f"{run.run_id}#1")
            loop._note_reply(cp, {"kind": "reply", "thread_id": "T-MGR-9", "text": "YES"})
            self.assertEqual(recorded(cp.run_key), {("thread", "T-MGR-9", "input")})

    def test_a_u4_request_is_recorded_for_the_routing_call_and_for_its_run(self):
        """The whole path, with the desk switched off so the U4 run makes no model call: the routing
        call's session and the run's key each carry the request, by "input"."""
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            rid = requests.create("T-EMP-1", "employee", TEXT, requester_id=LEO)
            control.kill("operator", "test")
            out = router.handle_request(run.run_id, requests.get(rid))
            self.assertEqual(recorded(run.run_id), {("request", rid, "input")})
            key = f"{run.run_id}#1"
            self.assertEqual(recorded(key), {("request", rid, "input")})
            self.assertEqual(out.end_reason, "killed")
            saved = checkpoints.load(key)
        self.assertEqual(saved.status, checkpoints.CANCELLED)
        self.assertEqual(saved.findings["end_reason"], "killed")


class KilledRun(ScratchTest):

    def test_the_loop_ends_killed_before_any_model_call(self):
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            control.kill("operator", "drill")
            out = loop.run_loop(run.run_id, use_case=NONSTANDARD, system="You handle requests.", user_content="Go.",
                                tools=TOOLS[NONSTANDARD], bound=router.BOUND, run_key=control.run_key(run.run_id, 1))
            lines = read_trace(run.trace_path)
        self.assertEqual(out.end_reason, "killed")
        self.assertIn("switched off by the operator", out.text)
        self.assertEqual([x for x in lines if x["type"] in ("model_call", "tool_call")], [])

    def test_a_kill_flag_that_cannot_be_read_ends_the_run_too(self):
        with fixed_run(TASK, f"u4-{uuid.uuid4().hex[:8]}") as run:
            with mock.patch.object(control, "killed", side_effect=OSError("unreadable")):
                out = loop.run_loop(run.run_id, use_case=NONSTANDARD, system="You handle requests.",
                                    user_content="Go.", tools=TOOLS[NONSTANDARD], bound=router.BOUND,
                                    run_key=control.run_key(run.run_id, 1))
        self.assertEqual(out.end_reason, "killed")

    def test_a_killed_runs_checkpoint_is_cancelled_not_failed(self):
        cp = checkpoints.new_run("s-killed", NONSTANDARD, "the task")
        checkpoints.end_turn(cp, "killed")
        saved = checkpoints.load(cp.run_key)
        self.assertEqual(saved.status, checkpoints.CANCELLED)
        self.assertIn(saved.status, checkpoints.ENDED)
        self.assertEqual(saved.findings["end_reason"], "killed")
