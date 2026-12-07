"""experiments/analysis/first_failures.py's table (--table): the rows the reader fills in for the table of
first failures, and what was slow, costly or varied between sweeps. No model, no tokens. Owner: Shruti Tewaney."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments" / "analysis"))

import first_failures as ff  # noqa: E402


def row(task, sweep, passed, cost, calls, turn, warnings=(), reason="", arm="arm", task_file=None):
    return {"arm": arm, "task": task, "sweep": sweep, "run_id": f"{arm}-{task}-s{sweep:02d}-abc123", "passed": passed,
            "reason": reason, "task_file": task_file, "cost_usd": cost, "end_reasons": [],
            "warnings": list(warnings),
            "costs": {"refused_or_rejected": 0, "tool_errors": 0, "critique_fails": 0, "plan_versions": 0,
                      "approvals_asked": 0, "escalations": 0, "model_calls": calls, "tokens": 0, "slowest_turn_s": turn}}


class OwnerTest(unittest.TestCase):
    def test_the_task_file_names_its_owner(self):
        self.assertEqual(ff.owner_of("tasks/t10_gated_reply.yaml"), "Shruti Tewaney")
        self.assertEqual(ff.owner_of("tasks/launch/l01_everyday.yaml"), "Vipin Mourya")

    def test_else_the_check_does(self):
        # tasks/t01_standard_jira.yaml names no owner; its check, checks/t01_standard_jira.py, does
        self.assertNotIn("Owner:", (ff.ROOT / "tasks/t01_standard_jira.yaml").read_text())
        self.assertEqual(ff.owner_of("tasks/t01_standard_jira.yaml"), "Aman Panigrahi")

    def test_no_file_no_owner(self):
        self.assertEqual(ff.owner_of(None), "?")
        self.assertEqual(ff.owner_of("tasks/no_such_task.yaml"), "?")


class TableTest(unittest.TestCase):
    ROWS = [row("t01", 1, True, 0.001, 2, 3.0), row("t01", 2, True, 0.003, 4, 5.5),
            row("l11a", 1, False, 0.002, 1, 1.2, [{"line": 7, "what": "ended unsupported_instruction: it names | X"}],
                "no reply says it matches no one"),
            row("l11a", 2, False, 0.004, 1, 1.4, reason="no reply says it matches no one"),
            row("l03a", 1, True, 0.010, 6, 9.0), row("l03a", 2, False, 0.020, 8, 12.0, reason="no question to Leo")]

    def test_a_row_per_failing_run_with_its_first_warning_and_an_empty_column_for_the_reader(self):
        text = ff.table(self.ROWS)
        self.assertIn("3 of 6 runs passed their check, and the judge where it judged; 3 failed (0 of them on the judge alone).", text)
        failing = [line for line in text.splitlines() if line.startswith("| `arm-")]
        self.assertEqual(len(failing), 3)
        self.assertTrue(all(ff.UNREAD in line for line in failing))
        first = next(line for line in failing if "l11a-s01" in line)
        self.assertIn("`:7` ended unsupported_instruction: it names / X", first)   # a "|" would break the table
        second = next(line for line in failing if "l11a-s02" in line)
        self.assertIn("none: the check's reason is the first sign", second)

    def test_each_task_with_what_varied_between_sweeps(self):
        by_task = {v["task"]: v for v in ff.variation(self.ROWS)}
        self.assertEqual((by_task["t01"]["passed"], by_task["t01"]["runs"], by_task["t01"]["varied"]), (2, 2, False))
        self.assertEqual((by_task["l11a"]["passed"], by_task["l11a"]["varied"]), (0, False))   # fails every time
        self.assertTrue(by_task["l03a"]["varied"])                                          # passes some sweeps
        self.assertEqual(by_task["l03a"]["model_calls"], (6, 8))
        self.assertEqual(by_task["l03a"]["slowest_turn_s"], 12.0)
        self.assertEqual(by_task["t01"]["cost_p99"], 0.00298)   # interpolated, as eval/trajectory.py
        self.assertIn("| arm | l03a | ? | 1 of 2 | yes | $0.0150 | $0.0199 | 6–8 | 12.0 s | 0 | 0 |", ff.table(self.ROWS))


class OurRecordsTest(unittest.TestCase):
    def test_the_pilots_committed_records(self):
        folder = ff.ROOT / "results" / "pilot-gate"
        if not folder.exists():
            self.skipTest("results/pilot-gate/ is not in this checkout")
        text = ff.table(ff.read(folder))
        self.assertIn("14 of 15 runs passed their check, and the judge where it judged; 1 failed (0 of them on the judge alone).", text)
        self.assertIn("`pilot-gate-l02a_approval_yes-s02-f48319`", text)

    def test_a_run_the_judge_fails_is_a_failing_run(self):
        # The gate passes a judged task only when its check and the judge both pass it.
        folder = ff.ROOT / "results" / "model-current"
        if not (folder / "judge").exists():
            self.skipTest("results/model-current/judge/ is not in this checkout")
        rows = {r["run_id"]: r for r in ff.read(folder)}
        r = rows["model-current-l10_no_rule-s01-ad9a53"]
        self.assertFalse(r["passed"])
        self.assertEqual(r["judge"], "fail")
        self.assertTrue(r["reason"].startswith("the judge (F1): "))
        self.assertIn("23 of them on the judge alone", ff.table(list(rows.values())))


if __name__ == "__main__":
    unittest.main()
