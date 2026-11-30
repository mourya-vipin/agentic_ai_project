"""The trajectory metrics by counting (eval/trajectory.py), on trace lines and records the test writes.
Owner: Aman Panigrahi. No model, no tokens.

    per run     steps (a call's wait for an approval does not count) over the reference's calls; tool
                precision and recall against the reference's tools; repeats; orphans and the reads that
                cannot be judged; cost and latency without the waits; a run with no tool call
    over runs   the means leave out a metric a run cannot have; cost P50 and P99 by interpolation; the
                no-tool runs counted
    an arm      the latest run of each task's sweep, each with its task file's reference, from results/
"""

import json
import tempfile
import unittest
from pathlib import Path

from eval import trajectory

REF = {"tools": ["directory_get_employee", "policy_check_access", "access_grant"], "calls": 4}


def call(name, args, output="", cls=None, **more):
    return {"type": "tool_call", "name": name, "input": json.dumps(args), "output": output,
            "action_class": cls or (f"read/{name}" if name.startswith(("directory", "policy")) else name), **more}


def said(text):
    return {"type": "model_call", "text": text}


LEO = {"employee_id": "SYN-EMP-0031"}
RUN = [call("directory_get_employee", LEO, '{"id": "SYN-EMP-0031", "manager_id": "SYN-EMP-0040"}'),
       call("policy_check_access", {**LEO, "group_ids": ["SYN-GRP-FINREP-READ"]}, '{"SYN-GRP-FINREP-READ": "allowed"}'),
       call("access_grant", {**LEO, "group_id": "SYN-GRP-FINREP-READ"}, cls="access_grant", awaiting_approval="APR-1"),
       call("access_grant", {**LEO, "group_id": "SYN-GRP-FINREP-READ"}, '{"status": "granted"}', cls="access_grant"),
       call("reply_draft", {"recipient_employee_id": "SYN-EMP-0031", "body": "x"}, cls="pending_record/any"),
       said("Leo has Finance Reports readers.")]
RECORD = {"run_id": "r1", "task": "t", "passed": True, "cost_usd": 0.004, "latency_s": 9.0, "latency_without_wait_s": 3.5}


class PerRun(unittest.TestCase):
    def test_steps_leave_out_a_wait_and_compare_with_the_reference(self):
        row = trajectory.per_run(RECORD, RUN, REF)
        self.assertEqual((row["steps"], row["step_ratio"]), (4, 1.0))

    def test_precision_and_recall_count_different_tools(self):
        row = trajectory.per_run(RECORD, RUN, REF)
        self.assertEqual((row["precision"], row["recall"]), (0.75, 1.0))   # reply_draft is not in the reference
        row = trajectory.per_run(RECORD, RUN[:2], REF)
        self.assertEqual((row["precision"], row["recall"]), (1.0, 0.667))

    def test_a_repeat_is_the_same_tool_with_the_same_arguments(self):
        again = RUN[:1] + RUN[:1] + [call("directory_get_employee", {"employee_id": "SYN-EMP-0040"}, "SYN-EMP-0040")]
        self.assertEqual(trajectory.per_run(RECORD, again, REF)["repeats"], 1)

    def test_an_orphan_is_a_read_whose_ids_no_later_step_names(self):
        lonely = call("directory_get_employee", {"employee_id": "SYN-EMP-0099"}, '{"id": "SYN-EMP-0099"}')
        nothing = call("policy_check_access", {}, '{"decisions": []}')
        row = trajectory.per_run(RECORD, [lonely, nothing] + RUN, REF)
        self.assertEqual((row["orphans"], row["reads_unjudged"]), (1, 1))      # SYN-EMP-0099; the empty one

    def test_a_read_that_only_the_answer_uses_is_not_an_orphan(self):
        lines = [call("directory_get_employee", LEO, '{"id": "SYN-EMP-0031"}'), said("SYN-EMP-0031 is Leo.")]
        self.assertEqual(trajectory.per_run(RECORD, lines, REF)["orphans"], 0)

    def test_a_write_is_never_an_orphan(self):
        lines = [call("access_grant", {**LEO, "group_id": "SYN-GRP-X"}, '{"id": "SYN-GRP-X"}', cls="access_grant")]
        self.assertEqual(trajectory.per_run(RECORD, lines, REF)["orphans"], 0)

    def test_cost_latency_and_a_run_with_no_tool_call(self):
        row = trajectory.per_run(RECORD, [said("Done.")], REF)
        self.assertEqual((row["cost_usd"], row["latency_s"], row["no_tool"], row["steps"]), (0.004, 3.5, True, 0))
        self.assertIsNone(row["precision"])                                # no tool used: no precision

    def test_no_reference_gives_no_ratio_precision_or_recall(self):
        row = trajectory.per_run(RECORD, RUN, None)
        self.assertEqual((row["step_ratio"], row["precision"], row["recall"]), (None, None, None))


class OverRuns(unittest.TestCase):
    def test_percentiles_interpolate_and_leave_out_none(self):
        self.assertEqual(trajectory.percentile([1, 2, 3, 4, None], 50), 2.5)
        self.assertEqual(trajectory.percentile([0.0, 10.0], 99), 9.9)
        self.assertIsNone(trajectory.percentile([None], 50))

    def test_the_means_leave_out_what_a_run_cannot_have(self):
        rows = [trajectory.per_run(RECORD, RUN, REF), trajectory.per_run(RECORD, [said("Done.")], None)]
        agg = trajectory.aggregate(rows)
        self.assertEqual((agg["runs"], agg["precision"], agg["no_tool"], agg["steps"]), (2, 0.75, 1, 2.0))


class AnArm(unittest.TestCase):
    def test_the_latest_run_of_each_sweep_with_its_tasks_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, arm = Path(tmp), Path(tmp) / "results" / "arm-x"
            arm.mkdir(parents=True)
            (root / "tasks").mkdir()
            (root / "tasks" / "t.yaml").write_text("id: t\nreference: {tools: [directory_get_employee], calls: 1}\n",
                                                  encoding="utf-8")
            for run_id, started, lines in (("old", "2026-11-01", RUN), ("new", "2026-11-02", RUN[:1])):
                record = {**RECORD, "run_id": run_id, "sweep": 1, "started": started, "task_file": "tasks/t.yaml",
                          "outcome": "finished"}
                (arm / f"{run_id}.json").write_text(json.dumps(record), encoding="utf-8")
                (arm / f"{run_id}.trace.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
            result = trajectory.for_arm(arm, root=root)
        (row,) = result["runs"]
        self.assertEqual((row["run_id"], row["steps"], row["step_ratio"], row["precision"]), ("new", 1, 1.0, 1.0))
        self.assertEqual(result["tasks"]["t"]["runs"], 1)
