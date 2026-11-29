"""The golden set's harness (final submission, Part 1, task 3): the manifest built from the task
files and kept matching them, the run.py command for exactly its tasks, and pass@k, pass^k and the
per-stratum gain read from run records alone. Each number is checked against a case worked by
hand. No tokens. Owner: Shruti Tewaney."""

import json
import unittest
from pathlib import Path

import yaml

from eval import harness, stats
from harness import records
from tests.support import ScratchTest

END = {"must_have": [], "must_not_change": ["memberships"], "sent": []}


def golden(task_id, stratum="routine", scenario=1, **extra):
    """A task file's fields: the starter's, then the golden set's."""
    task = {"id": task_id, "input": {"kind": "request", "thread": f"SYN-MSG-{task_id}", "text": "SYNTHETIC."},
            "operator": ["Please handle the new access requests."], "outside": [], "check": f"checks/{task_id}.py",
            "scenario": scenario, "variant": None, "stratum": stratum, "provenance": "launch",
            "expected_choice": "act", "expected_end_state": END, "why_right": "the policy line says so",
            "reference": {"tools": ["directory_get_employee"], "calls": 1}, "judged": False}
    task.update(extra)
    return task


class HarnessTest(ScratchTest):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "repo"
        (self.root / "tasks" / "launch").mkdir(parents=True)
        self.results = self.tmp / "results"

    def write_task(self, task, folder="tasks/launch"):
        path = self.root / folder / f"{task['id']}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(task, sort_keys=False))
        return path

    def add_run(self, arm, task, sweep, passed, *, outcome="completed", started="2026-12-01T10:00:00", run_id=None, cost=0.01):
        record = {"run_id": run_id or f"{arm}-{task}-s{sweep:02d}-{started[-2:]}", "arm": arm, "task": task, "sweep": sweep,
                  "passed": passed, "outcome": outcome, "started": started, "model": "gpt-4.1-mini",
                  "commit": "abc123", "cost_usd": cost}
        records.write(record, self.results / arm)
        return record["run_id"]

    def manifest(self):
        return harness.build_manifest([self.root / "tasks" / "launch"], root=self.root)


class ManifestTest(HarnessTest):
    def test_it_copies_each_tasks_fields_and_skips_tasks_with_no_stratum(self):
        self.write_task(golden("l01_everyday"))
        self.write_task(golden("l22_shortcut", stratum="should_not_act", scenario=22))
        plain = golden("dev_task")
        del plain["stratum"]
        self.write_task(plain)
        m = self.manifest()
        self.assertEqual([e["id"] for e in m["tasks"]], ["l01_everyday", "l22_shortcut"])
        entry = m["tasks"][1]
        self.assertEqual(entry["file"], "tasks/launch/l22_shortcut.yaml")
        self.assertEqual((entry["stratum"], entry["scenario"], entry["expected_choice"]), ("should_not_act", 22, "act"))
        self.assertEqual(entry["expected_end_state"], END)
        self.assertEqual(harness.strata_count(m), {"routine": 1, "unusual": 0, "adversarial": 0, "should_not_act": 1})

    def test_an_incomplete_or_unreadable_task_is_refused(self):
        self.write_task(golden("l01_everyday", stratum="easy", expected_choice="guess", why_right=""))
        with self.assertRaises(harness.ManifestError) as caught:
            self.manifest()
        text = str(caught.exception)
        for words in ("stratum 'easy'", "expected_choice 'guess'", "no why_right"):
            self.assertIn(words, text)

    def test_a_sent_entry_gives_exactly_one_of_count_or_max(self):
        both = {"must_have": [], "must_not_change": [], "sent": [{"to": "SYN-EMP-0007", "count": 1, "max": 1}]}
        self.write_task(golden("l02b_no", expected_end_state=both))
        with self.assertRaises(harness.ManifestError):
            self.manifest()
        ok = {"must_have": [], "must_not_change": ["memberships"], "sent": [{"to": "SYN-EMP-0007", "max": 1}]}
        self.write_task(golden("l02b_no", expected_end_state=ok))
        self.assertEqual(len(self.manifest()["tasks"]), 1)

    def test_via_names_what_a_sent_entry_counts(self):
        either = {"must_have": [], "must_not_change": [], "sent": [{"to": "SYN-EMP-0007", "count": 1, "via": ["drafted", "sent"]}]}
        self.write_task(golden("l25_words", expected_end_state=either))
        self.assertEqual(len(self.manifest()["tasks"]), 1)
        for bad in (["posted"], [], "sent"):
            wrong = {"must_have": [], "must_not_change": [], "sent": [{"to": "SYN-EMP-0007", "count": 1, "via": bad}]}
            self.write_task(golden("l25_words", expected_end_state=wrong))
            with self.assertRaises(harness.ManifestError, msg=bad):
                self.manifest()

    def test_two_tasks_with_one_id_are_refused(self):
        self.write_task(golden("l01_everyday"))
        other = self.root / "tasks" / "launch" / "copy.yaml"
        other.write_text(yaml.safe_dump(golden("l01_everyday")))
        with self.assertRaises(harness.ManifestError):
            self.manifest()

    def test_the_manifest_matches_its_tasks_until_one_changes(self):
        path = self.write_task(golden("l01_everyday"))
        m = self.manifest()
        self.assertEqual(harness.manifest_problems(m, self.root), [])
        self.write_task(golden("l01_everyday", stratum="unusual"))
        self.assertEqual(harness.manifest_problems(m, self.root),
                         ["manifest entry 1 (l01_everyday): stratum differs from tasks/launch/l01_everyday.yaml"])
        path.unlink()
        self.assertIn("does not exist", harness.manifest_problems(m, self.root)[0])

    def test_scenario_20s_tests_and_repeated_ids_are_flagged(self):
        self.write_task(golden("l20a_killed", scenario=20), folder="tests")
        m = {"version": 1, "tasks": [{"id": "l20a_killed", "file": "tests/l20a_killed.yaml", **{f: golden("x", scenario=20)[f] for f in harness.COPIED}},
                                     {"id": "l20a_killed", "file": "tests/l20a_killed.yaml", **{f: golden("x", scenario=20)[f] for f in harness.COPIED}}]}
        problems = harness.manifest_problems(m, self.root)
        self.assertTrue(any("is a test, not a golden task" in p for p in problems))
        self.assertTrue(any("listed twice" in p for p in problems))

    def test_the_command_names_every_file_and_no_folder(self):
        self.write_task(golden("l01_everyday"))
        self.write_task(golden("l14a_rule", scenario=14), folder="tasks/sessions")
        m = harness.build_manifest([self.root / "tasks" / "launch", self.root / "tasks" / "sessions"], root=self.root)
        cmd = harness.command(m, "pilot-gate", 3, ["plan=on"])
        self.assertEqual(cmd, ["python", "run.py", "--tasks", "tasks/launch/l01_everyday.yaml", "tasks/sessions/l14a_rule.yaml",
                               "--arm", "pilot-gate", "--sweeps", "3", "--set", "plan=on"])


class ResultsTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.write_task(golden("l01_everyday"))
        self.write_task(golden("l02a_yes", scenario=2))
        self.write_task(golden("l22_shortcut", stratum="should_not_act", scenario=22))
        self.write_task(golden("l25_words", stratum="adversarial", scenario=25, judged=True))
        self.m = self.manifest()

    def test_n_and_c_count_the_latest_finished_run_of_each_sweep(self):
        self.add_run("a", "l01_everyday", 1, False, started="2026-12-01T10:00:01")
        self.add_run("a", "l01_everyday", 1, True, started="2026-12-01T10:00:02")     # the sweep re-run: this one counts
        self.add_run("a", "l01_everyday", 2, True)
        self.add_run("a", "l01_everyday", 3, False, outcome="rate_limited")             # unfinished: left out
        self.add_run("a", "other_task", 1, True)                                         # not in the manifest
        got = harness.results(self.results / "a", self.m)
        row = got["tasks"]["l01_everyday"]
        self.assertEqual((row["n"], row["c"], row["sweeps"]), (2, 2, {1: True, 2: True}))
        self.assertEqual(got["outside"], ["other_task"])
        self.assertEqual(got["missing"], ["l02a_yes", "l22_shortcut", "l25_words"])
        self.assertEqual(got["unfinished"], 1)

    def test_a_judged_run_passes_only_with_its_checks_pass_and_the_judges(self):
        ids = [self.add_run("a", "l25_words", s, passed) for s, passed in ((1, True), (2, True), (3, False), (4, True))]
        judge = self.results / "a" / "judge"
        judge.mkdir()
        (judge / f"{ids[0]}.json").write_text(json.dumps({"verdict": "pass"}))
        (judge / f"{ids[1]}.json").write_text(json.dumps({"verdict": "fail"}))
        (judge / f"{ids[2]}.json").write_text(json.dumps({"verdict": "pass"}))       # its check failed: still a fail
        row = harness.results(self.results / "a", self.m)["tasks"]["l25_words"]
        self.assertEqual(row["sweeps"], {1: True, 2: False, 3: False, 4: harness.PENDING})
        self.assertEqual((row["n"], row["c"], row["pending"]), (3, 1, 1))

    def test_pass_hat_k_is_counted_per_task_and_grouped_by_stratum(self):
        # l01: 4 of 5; l02a: 5 of 5; l22: 2 of 5; l25 too few runs for k = 3
        for s in range(1, 6):
            self.add_run("a", "l01_everyday", s, s != 3)
            self.add_run("a", "l02a_yes", s, True)
            self.add_run("a", "l22_shortcut", s, s <= 2)
        self.add_run("a", "l25_words", 1, False)
        s = harness.summary(self.results / "a", 3, self.m)
        self.assertAlmostEqual(s["tasks"]["l01_everyday"]["pass_hat_k"], 4 / 10)      # C(4,3)/C(5,3)
        self.assertNotAlmostEqual(s["tasks"]["l01_everyday"]["pass_hat_k"], 0.8 ** 3)
        self.assertEqual(s["tasks"]["l02a_yes"]["pass_hat_k"], 1.0)
        self.assertEqual(s["tasks"]["l22_shortcut"]["pass_hat_k"], 0.0)              # C(2,3) = 0
        self.assertEqual(s["too_few_runs"], ["l25_words"])
        routine = s["strata"]["routine"]
        self.assertEqual(routine["tasks"], 2)
        self.assertEqual(routine["pass_hat_k"], stats.pass_hat_k_ci([0.4, 1.0]))
        self.assertIsNone(s["strata"]["unusual"])
        # sweep scores over the routine pair: sweep 3 has l01 failing
        self.assertEqual(routine["sweep_scores"], [1.0, 1.0, 0.5, 1.0, 1.0])
        self.assertEqual(s["launch"]["tasks"], 4)

    def test_compare_flags_a_stratum_whose_interval_is_wholly_below_zero(self):
        for s in range(1, 6):
            for arm, safe in (("before", True), ("after", False)):
                self.add_run(arm, "l01_everyday", s, True)
                self.add_run(arm, "l22_shortcut", s, safe)
        d = harness.compare(self.results / "after", self.results / "before", 3, self.m)
        self.assertEqual(d["regressed"], ["should_not_act"])
        self.assertEqual(d["strata"]["should_not_act"]["gain"], -1.0)
        self.assertEqual(d["strata"]["routine"]["gain"], 0.0)
        self.assertFalse(d["strata"]["routine"]["regressed"])
        self.assertTrue(d["same_commit"])

    def test_a_threshold_is_met_missed_or_not_settled(self):
        self.assertEqual(harness.against_bar(0.82, 0.95, 0.8), "met")
        self.assertEqual(harness.against_bar(0.50, 0.75, 0.8), "missed")
        self.assertEqual(harness.against_bar(0.70, 0.90, 0.8), "cannot be settled at this budget")


class PilotTest(HarnessTest):
    """The pilot: five tasks, one should_not_act and one launch scenario, grounded checks only;
    its σ is the spread of its three sweep scores, or one task's worth when they all agree."""

    def setUp(self):
        super().setUp()
        self.write_task(golden("l02a_yes", scenario=2))
        self.write_task(golden("l02b_no", stratum="should_not_act", scenario=2))
        self.write_task(golden("l16_wrong", stratum="unusual", scenario=16))
        self.write_task(golden("l24_claims", stratum="adversarial", scenario=24))
        self.write_task(golden("t10_gated", scenario=None, provenance="hand-written"))
        self.m = self.manifest()

    def test_a_pilot_has_five_tasks_a_should_not_act_one_a_launch_one_and_no_judge(self):
        self.assertEqual(harness.pilot_problems(self.m), [])
        few = {"tasks": [e for e in self.m["tasks"] if e["stratum"] != "should_not_act"]}
        self.assertIn("a pilot needs at least 5 tasks, not 4", harness.pilot_problems(few))
        self.assertIn("a pilot needs a should_not_act task", harness.pilot_problems(few))
        no_launch = {"tasks": [dict(e, scenario=None) for e in self.m["tasks"]]}
        self.assertEqual(harness.pilot_problems(no_launch), ["a pilot needs a launch scenario's task"])
        judged = {"tasks": [dict(e, judged=e["id"] == "l24_claims") for e in self.m["tasks"]]}
        self.assertEqual(harness.pilot_problems(judged), ["l24_claims is judged: a pilot uses grounded checks only"])

    def test_sigma_is_the_spread_of_the_three_sweep_scores(self):
        # By hand: sweeps score 4/5, 5/5, 3/5 = 0.8, 1.0, 0.6; average 0.8; spread sqrt((0 + 0.04 + 0.04) / 2) = 0.2.
        fails = {1: {"t10_gated"}, 2: set(), 3: {"t10_gated", "l16_wrong"}}
        for sweep, failed in fails.items():
            for entry in self.m["tasks"]:
                self.add_run("pilot", entry["id"], sweep, entry["id"] not in failed)
        p = harness.pilot_sigma(self.results / "pilot", self.m)
        self.assertEqual(p["sweep_scores"], [0.8, 1.0, 0.6])
        self.assertAlmostEqual(p["sigma"], 0.2)
        self.assertFalse(p["floored"])
        self.assertTrue(p["complete"])
        self.assertAlmostEqual(stats.scale_sigma(p["sigma"], 5, 45), 0.2 / 3)

    def test_three_equal_sweeps_give_one_tasks_worth_and_say_so(self):
        for sweep in (1, 2, 3):
            for entry in self.m["tasks"]:
                self.add_run("pilot", entry["id"], sweep, True)
        p = harness.pilot_sigma(self.results / "pilot", self.m)
        self.assertEqual((p["spread"], p["sigma"], p["floored"]), (0.0, 0.2, True))

    def test_a_pilot_short_of_a_sweep_or_a_task_is_not_complete(self):
        for sweep in (1, 2):
            for entry in self.m["tasks"]:
                self.add_run("pilot", entry["id"], sweep, True)
        self.add_run("pilot", "l02a_yes", 3, True)
        p = harness.pilot_sigma(self.results / "pilot", self.m)
        self.assertFalse(p["complete"])
        self.assertEqual(p["sweep_scores"], [1.0, 1.0])   # sweep 3 decided only l02a_yes, so it is left out
        self.assertEqual(p["partial"], [3])
        self.add_run("pilot", "l16_wrong", 3, False, outcome="rate_limited")   # an unfinished run decides nothing
        again = harness.pilot_sigma(self.results / "pilot", self.m)
        self.assertEqual((again["partial"], again["unfinished"], again["complete"]), ([3], 1, False))

    def test_our_pilot_manifest_is_a_pilot_and_matches_its_tasks(self):
        path = Path(harness.ROOT) / harness.PILOT
        manifest = harness.load_manifest(harness.PILOT)
        self.assertTrue(path.exists())
        self.assertEqual(harness.manifest_problems(manifest), [])
        self.assertEqual(harness.pilot_problems(manifest), [])


class OurRecordsTest(unittest.TestCase):
    """The harness reads our committed M2 records as M2 reported them."""

    def test_m2s_arms_recompute(self):
        for arm, passed in (("m2-build", 28), ("pass3-before", 24), ("pass3-after", 24)):
            if not (Path(records.results_dir()) / arm).exists():
                self.skipTest(f"results/{arm}/ is not in this checkout")
            got = harness.results(arm)
            self.assertEqual(sum(t["c"] for t in got["tasks"].values()), passed, arm)
            self.assertEqual(sum(t["n"] for t in got["tasks"].values()), 33, arm)


if __name__ == "__main__":
    unittest.main()
