"""The accuracy-cost plot (experiments/analysis/plot.py): which configurations no other beats on both accuracy and
cost, the cheapest of them that meets the accuracy needed, and the numbers read back from committed results. No
tokens. Owner: Vipin Mourya."""

import sys
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "analysis"))

import plot  # noqa: E402


def config(name, accuracy, cost, p99=None):
    return {"name": name, "accuracy": accuracy, "cost_per_run": cost, "cost_p50": cost,
            "cost_p99": cost if p99 is None else p99, "runs": 30, "passed": 20, "k": 3, "tokens_per_run": 1000}


class FrontierTest(unittest.TestCase):
    def test_a_configuration_beaten_on_both_is_dominated(self):
        configs = plot.mark_frontier([config("cheap", 0.70, 0.002), config("good", 0.90, 0.004),
                                      config("worse", 0.60, 0.003), config("tie", 0.90, 0.005)])
        self.assertEqual({c["name"]: c["undominated"] for c in configs},
                         {"cheap": True, "good": True, "worse": False, "tie": False})

    def test_the_choice_is_the_cheapest_undominated_that_meets_the_need(self):
        configs = plot.mark_frontier([config("cheap", 0.70, 0.002), config("good", 0.90, 0.004)])
        self.assertEqual(plot.choose(configs, 0.80)["name"], "good")
        self.assertEqual(plot.choose(configs, 0.60)["name"], "cheap")
        self.assertIsNone(plot.choose(configs, 0.95))

    def test_the_svg_names_every_configuration_and_uses_plain_colours(self):
        configs = plot.mark_frontier([config("cheap", 0.70, 0.002), config("good", 0.90, 0.004)])
        svg = plot.svg(configs, plot.choose(configs, 0.8), 0.8, "t")
        self.assertIn("cheap", svg)
        self.assertIn("good (the choice)", svg)
        self.assertIn("needed 0.80", svg)
        self.assertNotIn("var(--", svg)                    # any renderer reads it


class CommittedResultsTest(unittest.TestCase):
    def test_pass3s_arms_read_back_as_the_ledger_says(self):
        before = plot.configuration(ROOT / "results" / "pass3-before", 1)
        after = plot.configuration(ROOT / "results" / "pass3-after", 1)
        self.assertEqual((before["runs"], before["passed"]), (33, 24))
        self.assertEqual((after["runs"], after["passed"]), (33, 24))
        self.assertLess(after["cost_per_run"], before["cost_per_run"])      # $0.1720 against $0.1976 an arm

    def test_k_past_a_tasks_runs_is_refused(self):
        with self.assertRaises(ValueError):
            plot.configuration(ROOT / "results" / "pass3-before", 4)


def record(task, passed=True, cost=0.01, unpriced=0):
    return {"task": task, "passed": passed, "cost_usd": cost, "unpriced_calls": unpriced, "tokens": {"total": 100}}


class RefusedArmsTest(unittest.TestCase):
    def test_an_arm_with_an_unpriced_call_is_refused_not_charted_at_no_cost(self):
        with mock.patch.object(plot, "runs_of", return_value=[record("t01"), record("t02", cost=None, unpriced=3)]):
            with self.assertRaisesRegex(ValueError, "no price"):
                plot.configuration(Path("free-arm"), 1)

    def test_arms_that_ran_different_tasks_do_not_compare(self):
        with mock.patch.object(plot, "runs_of", side_effect=[[record("t01"), record("t02")],
                                                             [record("t01"), record("t03")]]):
            a, b = plot.configuration(Path("a"), 1), plot.configuration(Path("b"), 1)
        with self.assertRaisesRegex(ValueError, "different tasks"):
            plot.same_tasks([a, b])
        plot.same_tasks([a, dict(a, name="a again")])                      # the same tasks compare


class JudgedRunsTest(unittest.TestCase):
    """A judged task's run passes only on the judge's pass, as the golden set's harness counts it (eval/harness.py)."""

    def test_the_judges_fail_and_a_pending_verdict_count_as_the_harness_counts_them(self):
        import json
        import tempfile
        judged = "tasks/launch/l10_no_rule.yaml"                         # judged: true in its task file
        runs = [dict(record("l10_no_rule"), task_file=judged, run_id=f"r{i}") for i in (1, 2, 3)]
        runs.append(dict(record("t01_standard_jira"), task_file="tasks/t01_standard_jira.yaml", run_id="r4"))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "judge").mkdir()
            for run_id, said in (("r1", "pass"), ("r2", "fail")):          # r3 has no verdict yet
                (Path(d) / "judge" / f"{run_id}.json").write_text(json.dumps({"verdict": said}))
            with mock.patch.object(plot, "runs_of", return_value=runs):
                c = plot.configuration(Path(d), 1)
        self.assertEqual((c["passed"], c["pending"]), (2, 1))             # r1 and t01 pass; r2 fails; r3 waits
        self.assertAlmostEqual(c["accuracy"], (1 / 2 + 1) / 2)            # l10 1 of 2 decided, t01 1 of 1
        self.assertIn("1 judged run(s) with no verdict yet", plot.table([dict(c, undominated=True)], None, 0.85))

    def test_pass5s_arms_pass_as_many_runs_as_the_harness_counts(self):
        sys.path.insert(0, str(ROOT))
        import yaml
        from eval import harness
        manifest = yaml.safe_load((ROOT / "eval" / "golden" / "v1" / "manifest.yaml").read_text())
        for arm in ("pass5-off", "pass5-on"):
            rows = harness.results(ROOT / "results" / arm, manifest)["tasks"].values()
            c = plot.configuration(ROOT / "results" / arm, 1)
            self.assertEqual(c["passed"], sum(r["c"] for r in rows), arm)    # 484 and 500, as the ledger gives


class PercentilesTest(unittest.TestCase):
    def test_a_percentile_lies_within_the_runs_measured(self):
        costs = [0.01] * 30 + [0.05, 0.20]
        self.assertEqual(plot.percentile(costs, 50), 0.01)
        self.assertGreater(plot.percentile(costs, 99), 0.05)
        self.assertLessEqual(plot.percentile(costs, 99), 0.20)
        self.assertEqual(plot.percentile([0.03], 99), 0.03)                 # one run is its own percentile

    def test_each_arm_carries_its_p50_and_p99_beside_the_mean(self):
        with mock.patch.object(plot, "runs_of", return_value=[record("t01", cost=0.01), record("t02", cost=0.01),
                                                             record("t03", cost=0.10)]):
            c = plot.configuration(Path("arm"), 1)
        self.assertEqual(c["cost_p50"], 0.01)
        self.assertLess(c["cost_p50"], c["cost_per_run"])
        self.assertLessEqual(c["cost_p99"], 0.10)

    def test_the_frontier_can_compare_the_dear_tail_instead_of_the_mean(self):
        cheap_on_average = config("steady-mean", 0.90, 0.004, p99=0.030)
        steady = config("steady", 0.90, 0.005, p99=0.006)
        by_mean = plot.mark_frontier([dict(cheap_on_average), dict(steady)])
        self.assertEqual(plot.choose(by_mean, 0.8)["name"], "steady-mean")
        by_p99 = plot.mark_frontier([dict(cheap_on_average), dict(steady)], "p99")
        self.assertEqual(plot.choose(by_p99, 0.8, "p99")["name"], "steady")
        svg = plot.svg(by_p99, plot.choose(by_p99, 0.8, "p99"), 0.8, "t", "p99")
        self.assertIn("cost of a run, P99 (USD)", svg)
        self.assertIn("P99", plot.table(by_p99, None, 0.8, "p99"))


class AxesTest(unittest.TestCase):
    """A dry run on Passes 6 and 7 drew ticks at 0.74 and $0.0029, and a label over the legend."""

    def test_ticks_fall_on_round_values_and_the_axis_ends_on_one(self):
        self.assertEqual([plot._step(v) for v in (0.0875, 0.05, 0.0015, 0.0074)], [0.1, 0.05, 0.002, 0.01])
        self.assertEqual(plot._ticks(0.6, 1.0, 0.1), [0.6, 0.7, 0.8, 0.9, 1.0])
        svg = plot.svg(plot.mark_frontier([config("plan", 1.0, 0.0035), config("loop", 0.702, 0.0052)]),
                       None, 0.9, "t", "mean")
        self.assertIn('text-anchor="end">0.60<', svg)                    # the baseline, at a tick
        self.assertIn(">$0.002<", svg)
        self.assertNotIn("0.74<", svg)

    def test_no_label_crosses_the_legend(self):
        import re
        configs = plot.mark_frontier([config("plan, protected facts on", 0.971, 0.0035),
                                      config("plan, protected facts off", 1.0, 0.0051),
                                      config("a long name at the dear end of the axis", 0.99, 0.0052)])
        svg = plot.svg(configs, plot.choose(configs, 0.9), 0.9, "t")
        legend = (594 - 8, 64 - 10, 594 + 110, 64 + 32)       # 760 wide, 70 left, 190 right: lx 594, ly 64
        for name in ("plan, protected facts on (the choice)", "plan, protected facts off",
                     "a long name at the dear end of the axis"):
            x, y, anchor = re.search(r'<text x="([\d.]+)" y="([\d.]+)" font-size="12" text-anchor="(\w+)">'
                                     + re.escape(name) + "<", svg).groups()
            x0 = float(x) if anchor == "start" else float(x) - 6.6 * len(name)
            box = (x0, float(y) - 12, x0 + 6.6 * len(name), float(y) + 2)
            with self.subTest(name=name):
                self.assertFalse(box[0] < legend[2] and legend[0] < box[2] and box[1] < legend[3] and legend[1] < box[3])
