"""The session span around every turn, the model-call spans, the spend charge and the cap
(agent/service.py, agent/loop.py, agent/router.py; Part 3, tasks 1 and 4). Owner: Aman Panigrahi.
No tokens: a fake model.

    - an operator turn is one session span on the console: its model calls, each charged to the
      session, and a terminal step with each run's state from the run store, all inside it;
    - the development trace keeps each model reply whole (content), for the game day's replay;
    - a stranger's reply is a session span on the outside channel, in the session of its run, and
      the operator's answer to an approval one on the console, in the session of the call;
    - over the cap, the routing call and the loop make no model call: the turn ends with the cap's
      own answer, and the loop with the end reason spend_cap.
"""

import uuid
from types import SimpleNamespace
from unittest import mock

from agent import approvals, checkpoints, control, loop, service, spend
from agent.bounds import Bound
from agent.ops import telemetry
from agent.router import NONSTANDARD, TOOLS
from harness import turns
from harness.paths import traces_dir
from harness.trace import read_trace
from harness.turns import Reply
from tests.fakes import ceiling, charges, fixed_release, spans_of, spend_used_up, steps
from tests.support import ScratchTest, fixed_run

TASK = {"id": "t_session_spans", "operator": ["Please handle the new access requests."], "outside": [],
        "check": "checks/example.py",
        "input": {"kind": "fact", "table": "employees", "id": "SYN-EMP-0164", "set": {"end_date": "2026-10-28"}}}
ASK = "Please handle the new access requests."


def by_kind(spans: list[dict], kind: str) -> list[dict]:
    return [s for s in spans if s["attributes"].get("kind") == kind]


class OperatorTurn(ScratchTest):
    def test_a_turn_is_one_session_span_with_its_model_calls_charged_and_a_terminal_step(self):
        run_id = f"spans-{uuid.uuid4().hex[:8]}"
        with fixed_run(TASK, run_id, backend="never-stops") as run:
            turns.operator_turn(run_id, ASK)
            spans = telemetry.read(telemetry.spans_path(run_id))
            lines = read_trace(run.trace_path)
            charged = charges(run_id)
        (session,) = by_kind(spans, "session")
        self.assertEqual(session["attributes"]["channel"], "console")
        self.assertTrue(session["attributes"]["release_id"].startswith("rel-"))
        calls = by_kind(spans, "model_call")
        self.assertIn("route_operator", [c["attributes"].get("purpose") for c in calls])
        model_lines = [x for x in lines if x["type"] == "model_call"]
        self.assertEqual(len(calls), len(model_lines))
        self.assertEqual(len(charged), len(model_lines))                  # every call charged to the session
        self.assertTrue(all(isinstance(x.get("content"), list) for x in model_lines))    # the whole reply
        (terminal,) = by_kind(spans, "terminal")
        self.assertEqual({s["trace_id"] for s in spans}, {session["trace_id"]})        # all in the turn's trace
        self.assertEqual(len(terminal["attributes"].get("run_keys", [])),
                         len(terminal["attributes"].get("statuses", [])))

    def test_over_the_cap_the_routing_call_is_not_made_and_the_turn_says_why(self):
        run_id = f"spans-{uuid.uuid4().hex[:8]}"
        with fixed_run(TASK, run_id, backend="never-stops") as run:
            spend.charge(run_id, tokens_in=0, tokens_out=0, cost=spend.ceiling() + 1, who="earlier")
            reply = turns.operator_turn(run_id, ASK)
            lines = read_trace(run.trace_path)
        self.assertIn("this session reached its spend cap", reply.text)
        self.assertEqual([x for x in lines if x["type"] == "model_call"], [])
        self.assertEqual([x["where"] for x in lines if x["type"] == "spend_cap"], ["routing"])


class TheLoop(ScratchTest):
    def test_over_the_cap_the_loop_ends_spend_cap_before_its_model_call(self):
        run_id = f"spans-{uuid.uuid4().hex[:8]}"
        with fixed_run(TASK, run_id, backend="never-stops") as run:
            spend.charge(run_id, tokens_in=0, tokens_out=0, cost=spend.ceiling(), who="earlier")
            out = loop.run_loop(run_id, use_case=NONSTANDARD, system="You handle requests.", user_content="Go.",
                                tools=TOOLS[NONSTANDARD], bound=Bound(), run_key=control.run_key(run_id, 1))
            lines = read_trace(run.trace_path)
        self.assertEqual(out.end_reason, spend.END_REASON)
        self.assertIn("this session reached its spend cap", out.text)
        self.assertEqual([x for x in lines if x["type"] == "model_call"], [])

    def test_a_spend_cap_run_is_saved_failed_with_its_end_reason(self):
        cp = checkpoints.new_run("s-capped", NONSTANDARD, "the task")
        checkpoints.end_turn(cp, spend.END_REASON)
        saved = checkpoints.load(cp.run_key)
        self.assertEqual((saved.status, saved.findings["end_reason"]), (checkpoints.FAILED, spend.END_REASON))


class OtherTurns(ScratchTest):
    def test_a_strangers_reply_is_a_session_span_on_the_outside_channel_in_its_runs_session(self):
        waiting = SimpleNamespace(session_id="s-out", run_key="s-out#1", waiting_for={"thread_id": "SYN-MSG-9"})
        with mock.patch.object(checkpoints, "waiting", return_value=[waiting]), \
                mock.patch.object(service, "_on_outside_reply", return_value=Reply("carried on")):
            self.assertEqual(service.on_outside_reply("SYN-MSG-9", "SYNTHETIC. Yes, go ahead.").text, "carried on")
        (session,) = by_kind(telemetry.read(traces_dir() / "s-out.spans.jsonl"), "session")
        self.assertEqual(session["attributes"]["channel"], "outside")

    def test_the_operators_answer_to_an_approval_is_a_session_span_in_the_calls_session(self):
        with mock.patch.object(approvals, "get", return_value={"id": "APR-0001", "session_id": "s-apr"}), \
                mock.patch.object(approvals, "decide", return_value=Reply("granted")):
            self.assertEqual(service.decide_approval("APR-0001", True).text, "granted")
        spans = telemetry.read(traces_dir() / "s-apr.spans.jsonl")
        self.assertEqual([s["attributes"]["channel"] for s in by_kind(spans, "session")], ["console"])
        self.assertEqual(len(by_kind(spans, "terminal")), 1)


class TheFakes(ScratchTest):
    """tests/fakes.py's stand-ins for the spans, the spend cap and the release identifier, which the
    other owners' tests use."""

    def test_charges_lists_each_charge_and_used_up_trips_the_next_call(self):
        spend.charge("s-fake", tokens_in=10, tokens_out=5, cost=0.01, who="planner")
        self.assertEqual(charges("s-fake"), [{"who": "planner", "tokens_in": 10, "tokens_out": 5, "cost": 0.01}])
        spend.ensure("s-fake")
        spend_used_up("s-fake")
        with self.assertRaises(spend.SpendCapTripped):
            spend.ensure("s-fake")
        self.assertEqual(charges("s-nobody"), [])

    def test_ceiling_sets_the_cap_for_its_block_only(self):
        # a value the file never holds, so the test does not depend on policy/spend.yaml's ceiling (#252 set it to
        # $0.05, this test's old value)
        from_file = spend.ceiling()
        with ceiling(0.0123):
            self.assertEqual(spend.left("s-fake"), 0.0123)
            spend_used_up("s-fake")
            self.assertEqual(charges("s-fake")[0]["cost"], 0.0123)
        self.assertEqual(spend.ceiling(), from_file)
        self.assertNotEqual(from_file, 0.0123)

    def test_spans_of_and_steps_read_back_a_session_with_its_fixed_release(self):
        with fixed_release("rel-fake"):
            with telemetry.session_span("s-fake", "console"):
                with telemetry.step("model_call", purpose="planner"):
                    pass
        spans = spans_of("s-fake")
        self.assertEqual([s["purpose"] for s in steps(spans, "model_call")], ["planner"])
        self.assertEqual({s["release_id"] for s in steps(spans, "session") + steps(spans, "model_call")}, {"rel-fake"})
