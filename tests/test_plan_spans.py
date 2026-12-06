"""The planned path's plan and plan_revision spans (agent/executor.py; agent/ops/telemetry.py's KINDS): one plan
span around the planner, its model calls inside it, ending with the accepted plan or the reason none was; one
plan_revision span per revision attempt, the reviser's call inside it. On t06's case with fake models, as
tests/test_plan.py runs it. No tokens. Owner: Shruti Tewaney."""

import uuid

from agent import approvals, executor
from agent.bounds import Bound
from agent.ops import telemetry
from harness.trace import read_trace
from tests import fakes
from tests.support import ScratchTest, fixed_run
from tests.test_plan import T06


class PlanSpansTest(ScratchTest):
    def run_planned(self, backend: str) -> None:
        """t06's plan inside a session span, as a console turn opens one; each approval it waits on is answered."""
        run_id = f"plan-spans-{uuid.uuid4().hex[:8]}"
        with fixed_run(T06, run_id, backend=f"tests.fakes:{backend}") as run:
            with telemetry.session_span(run_id, "console"):
                executor.run_planned(run_id, fakes.T06_TEXT, bound=Bound())
            for _ in range(5):
                waiting = approvals.pending()
                if not waiting:
                    break
                with telemetry.session_span(run_id, "console"):
                    approvals.decide(waiting[0]["id"], True, "scripted", who="scripted")
            self.spans = telemetry.read(telemetry.spans_path(run_id))
        self.lines = read_trace(run.trace_path)
        self.trace_name = run.trace_path.name

    def of(self, kind: str) -> list[dict]:
        return [s for s in self.spans if s["attributes"].get("kind") == kind]

    def inside(self, outer: dict, purpose: str) -> list[dict]:
        return [s for s in self.of("model_call")
                if s["parent_id"] == outer["span_id"] and s["attributes"].get("purpose") == purpose]

    def trace_line(self, ref: str) -> dict:
        name, line = ref.rsplit(":", 1)
        self.assertEqual(name, self.trace_name)
        return self.lines[int(line) - 1]


class AcceptedPlanTest(PlanSpansTest):
    def test_one_plan_span_with_the_accepted_plan_and_the_planners_call_inside_it(self):
        self.run_planned("GoodPlanner")
        (plan,) = self.of("plan")
        a = plan["attributes"]
        v1 = next(x for x in self.lines if x["type"] == "plan" and x["version"] == 1)
        self.assertEqual((a["accepted"], a["version"], a["attempts"]), (True, 1, 1))
        self.assertEqual(a["steps"], len(v1["plan"]["steps"]))
        self.assertEqual(list(a["tools"]), [s["tool"] for s in v1["plan"]["steps"]])
        self.assertEqual(a["use_case"], executor.USE_CASE)
        self.assertTrue(a["run_key"])
        self.assertEqual(len(self.inside(plan, "plan")), 1)
        self.assertEqual(self.trace_line(a["plan_ref"]), v1)                  # the span points at the plan's line

    def test_the_plan_span_ends_before_the_first_tool_call(self):
        self.run_planned("GoodPlanner")
        (plan,) = self.of("plan")
        first = min(s["start"] for s in self.of("tool_call"))
        self.assertLessEqual(plan["end"], first)

    def test_a_failing_checkpoint_gives_one_accepted_plan_revision_span(self):
        self.run_planned("GoodPlanner")
        (rev,) = self.of("plan_revision")
        a = rev["attributes"]
        v2 = next(x for x in self.lines if x["type"] == "plan" and x["version"] == 2)
        self.assertEqual((a["accepted"], a["attempt"], a["from_version"], a["version"], a["problems"]),
                         (True, 1, 1, 2, 0))
        self.assertEqual(a["checkpoint"], executor.CHECKPOINT)
        self.assertIn(fakes.LEGAL_HOLD, list(a["missing"]))
        self.assertEqual(a["steps"], len(v2["plan"]["steps"]))
        self.assertEqual(len(self.inside(rev, "revise")), 1)
        self.assertEqual(self.trace_line(a["plan_ref"]), v2)
        self.assertEqual(rev["status"], "UNSET")


class RejectedTest(PlanSpansTest):
    def test_a_plan_never_accepted_ends_its_span_with_the_end_reason_not_an_error(self):
        self.run_planned("BadPlanner")
        (plan,) = self.of("plan")
        a = plan["attributes"]
        self.assertEqual((a["accepted"], a["attempts"], a["end_reason"]),
                         (False, executor.MAX_REPLANS + 1, executor.PLAN_REJECTED))
        self.assertNotIn("version", a)
        self.assertEqual(len(self.inside(plan, "plan")), executor.MAX_REPLANS + 1)   # every try's call inside it
        self.assertEqual(plan["status"], "UNSET")
        self.assertEqual(self.of("plan_revision"), [])
        self.assertEqual(self.of("tool_call"), [])

    def test_each_rejected_revision_has_its_own_span_and_no_version(self):
        self.run_planned("BadReviser")
        revs = self.of("plan_revision")
        self.assertEqual([(r["attributes"]["attempt"], r["attributes"]["accepted"]) for r in revs],
                         [(n, False) for n in range(1, executor.MAX_REVISIONS + 1)])
        self.assertTrue(all(r["attributes"]["problems"] > 0 and "version" not in r["attributes"] for r in revs))
        self.assertTrue(all(len(self.inside(r, "revise")) == 1 for r in revs))
        self.assertEqual(self.of("plan")[0]["attributes"]["version"], 1)

    def test_content_stays_off_the_plan_spans(self):
        self.run_planned("GoodPlanner")
        spans = self.of("plan") + self.of("plan_revision")
        self.assertEqual(len(spans), 2)
        for span in spans:
            self.assertFalse(any(k.startswith(("args", "result", "prompt", "reply", "text")) for k in span["attributes"]))
            self.assertTrue(all(isinstance(t, str) and " " not in t for t in span["attributes"]["tools"]))


class OutsideASessionTest(ScratchTest):
    def test_without_a_session_span_the_planned_path_runs_as_before_and_writes_no_spans(self):
        run_id = f"plan-spans-{uuid.uuid4().hex[:8]}"
        with fixed_run(T06, run_id, backend="tests.fakes:GoodPlanner"):
            result = executor.run_planned(run_id, fakes.T06_TEXT, bound=Bound())
            self.assertEqual(telemetry.read(telemetry.spans_path(run_id)), [])
        self.assertEqual(result.end_reason, executor.AWAITING_APPROVAL)
