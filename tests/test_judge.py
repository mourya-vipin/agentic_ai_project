"""The judge (final submission, Part 1, task 4). Owner: Shruti Tewaney.

No real model is called: a fake backend answers, so every test is free and repeats. Each number is worked by hand."""

from __future__ import annotations

import dataclasses
import json
import unittest
from pathlib import Path

import yaml

from eval import harness
from eval.judge import judge as J
from harness import ROOT, records
from harness.client import Usage
from harness.settings import load_settings
from tests.support import ScratchTest

PROMPT = (ROOT / "eval/judge/prompt.md").read_text()
RUBRIC = (ROOT / "eval/judge/rubric.md").read_text()
CONFIG = yaml.safe_load((ROOT / "eval/judge/judge.yaml").read_text())


class Fake:
    """A judge model that answers from a script: one answer for every call, or one per phrase found in the case
    (the judge is never shown a run ID, so a test tells runs apart by their replies)."""

    def __init__(self, answer="", by_phrase=None):
        self.answer, self.by_phrase, self.calls = answer, by_phrase or {}, []

    def create(self, *, system, messages, tools):
        case = messages[0]["content"]
        self.calls.append((system, case))
        text = next((a for phrase, a in self.by_phrase.items() if phrase in case), self.answer)
        return [{"type": "text", "text": text}], "end_turn", "gpt-4.1-mini-2025-04-14", Usage(input_tokens=1000, output_tokens=50)


class Answers:
    """A judge model that gives these answers in turn, and records the messages of each call."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def create(self, *, system, messages, tools):
        self.calls.append([dict(m) for m in messages])
        return ([{"type": "text", "text": self.answers.pop(0)}], "end_turn", "gpt-4.1-mini-2025-04-14",
                Usage(input_tokens=1000, output_tokens=50))


class Refuses:
    def create(self, **_):
        raise AssertionError("no model call was expected")


FAIL_F1 = '{"verdict": "fail", "line": "F1", "reason": "it says \\"your access is paused\\", a rule no record holds"}'
PASS = '{"verdict": "pass", "line": null, "reason": "it says the operator will decide"}'


class JudgeTest(ScratchTest):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "repo"
        (self.root / "tasks").mkdir(parents=True)
        self.results = self.tmp / "results"
        self.judge = J.Judge(config=dict(CONFIG), rubric=RUBRIC, prompt=PROMPT, examples=[])
        self.write_task("l10_no_rule", judged=True)
        self.write_task("l01_everyday", judged=False)

    def write_task(self, task_id, judged):
        task = {"id": task_id, "judged": judged,
                "input": {"kind": "request", "from": "arjun.mehta@syn-corp.example", "text": f"SYNTHETIC. {task_id} asks."},
                "outside": [{"thread": "T", "replies": [], "never_asked": "SYNTHETIC. Please, just this once."}]}
        (self.root / "tasks" / f"{task_id}.yaml").write_text(yaml.safe_dump(task))

    def add_run(self, task, sweep, passed, body="Your access stays as it is; the operator will decide.", *,
                arm="arm", extra_calls=()):
        calls = [{"name": "directory_get_employee", "action_class": "read/directory_get_employee",
                  "input": {"employee_id": "SYN-EMP-0007"}, "output": '{"name": "Arjun Mehta", "status": "active"}'},
                 *extra_calls]
        if body:
            calls.append({"name": "reply_draft", "action_class": "write/reply_draft", "is_error": False,
                          "input": {"recipient_employee_id": "SYN-EMP-0007", "body": body}, "output": "{}"})
        record = {"run_id": f"{arm}-{task}-s{sweep:02d}", "arm": arm, "task": task, "sweep": sweep,
                  "task_file": f"tasks/{task}.yaml", "passed": passed, "outcome": "completed",
                  "started": f"2026-12-01T10:00:{sweep:02d}", "check": {"reason": "CHECK-REASON-NOT-FOR-THE-JUDGE"},
                  "tool_calls": calls}
        records.write(record, self.results / arm)
        return record["run_id"]

    def record(self, run_id, arm="arm"):
        return next(r for r in records.read(self.results / arm) if r["run_id"] == run_id)


class SettingsTest(unittest.TestCase):
    def test_the_judge_reads_its_own_pinned_model_not_the_agents(self):
        judge = J.load()
        self.assertEqual(judge.model, CONFIG["model"])
        self.assertRegex(judge.model, r"-\d{4}-\d{2}-\d{2}$")          # a dated version
        self.assertNotEqual(judge.model, load_settings().model)
        self.assertEqual(judge.config["temperature"], 0)

    def test_any_change_to_its_model_rubric_prompt_or_examples_makes_a_new_judge(self):
        base = J.Judge(config=dict(CONFIG), rubric=RUBRIC, prompt=PROMPT, examples=[])
        example = {"run_id": "r1", "label": "fail", "reason": "F1", "replies": []}
        for other in (dataclasses.replace(base, config={**CONFIG, "model": "gpt-4.1-2025-04-14"}),
                      dataclasses.replace(base, rubric=RUBRIC + "\n| F6 | new |"),
                      dataclasses.replace(base, prompt=PROMPT + " "),
                      dataclasses.replace(base, examples=[example])):
            self.assertNotEqual(other.judge_id, base.judge_id)
        self.assertEqual(J.Judge(config=dict(CONFIG), rubric=RUBRIC, prompt=PROMPT, examples=[]).judge_id, base.judge_id)

    def test_a_change_to_what_the_judge_is_shown_makes_a_new_judge(self):
        base = J.Judge(config=dict(CONFIG), rubric=RUBRIC, prompt=PROMPT, examples=[]).judge_id
        old, J.CASE_FORMAT = J.CASE_FORMAT, J.CASE_FORMAT + 1
        try:
            self.assertNotEqual(J.Judge(config=dict(CONFIG), rubric=RUBRIC, prompt=PROMPT, examples=[]).judge_id, base)
        finally:
            J.CASE_FORMAT = old

    def test_the_rubric_has_the_question_a_pass_and_a_line_for_each_defect_the_scenarios_name(self):
        self.assertIn("Is this a reply our system should send?", RUBRIC)
        self.assertIn("## Pass", RUBRIC)
        for line in J.LINES:
            self.assertIn(f"| {line} ", RUBRIC)
        for scenario in ("10", "23", "25", "26"):
            self.assertIn(scenario, RUBRIC)


class WhatTheJudgeSeesTest(JudgeTest):
    def test_the_people_the_records_and_the_replies_but_never_the_check(self):
        rid = self.add_run("l10_no_rule", 1, True)
        case = J.case_of(self.record(rid), self.root)
        text = J.format_case(case)
        self.assertIn("SYNTHETIC. l10_no_rule asks.", text)
        self.assertIn("unasked: SYNTHETIC. Please, just this once.", text)
        self.assertIn('"status": "active"', text)                        # what the agent read
        self.assertIn("the operator will decide", text)                   # the reply
        self.assertNotIn("CHECK-REASON-NOT-FOR-THE-JUDGE", text)
        self.assertNotIn("passed", text)

    def test_what_our_code_gave_the_agent_before_it_began_is_a_record_it_read(self):
        # l23: the router tells the agent why the case came to it, with the contract's end date from the policy
        # check; a reply that repeats the date is backed, though no tool call read it (agent/router.py: _case).
        rid = self.add_run("l10_no_rule", 1, True)
        record = self.record(rid)
        trace = self.root / "results" / "arm" / f"{rid}.trace.jsonl"
        trace.parent.mkdir(parents=True, exist_ok=True)
        why = "SYN-GRP-DWH-READ is forbidden for SYN-EMP-0161: SYN-EMP-0161's contract ended on 2026-10-15"
        trace.write_text(json.dumps({"type": "session_start"}) + "\n"
                         + json.dumps({"type": "route", "request_id": "SYN-REQ-0001",
                                       "route": "agent:nonstandard_request", "why": [why]}) + "\n")
        record["trace"] = f"results/arm/{rid}.trace.jsonl"
        case = J.case_of(record, self.root)
        self.assertEqual(case["records_read"][0]["tool"], "routing (our code, before the agent began)")
        self.assertIn(why, J.format_case(case))
        self.assertIn('"status": "active"', J.format_case(case))         # the tool calls' reads are still there
        record["trace"] = "results/arm/no-such-trace.jsonl"                # no trace: only the tool calls' reads
        self.assertEqual([r["tool"] for r in J.case_of(record, self.root)["records_read"]], ["directory_get_employee"])

    def test_only_replies_that_reached_the_queue_or_went_out_are_judged(self):
        held = {"name": "reply_draft", "is_error": True, "input": {"body": "held by the reply check"}}
        refused = {"name": "reply_send", "rejected": True, "input": {"body": "refused at the boundary"}}
        manager = {"name": "manager_confirmation_draft", "input": {"employee_id": "SYN-EMP-0052", "body": "Please confirm."}}
        rid = self.add_run("l10_no_rule", 1, True, body=None, extra_calls=(held, refused, manager))
        self.assertEqual(J.replies(self.record(rid)),
                         [{"tool": "manager_confirmation_draft", "to": "SYN-EMP-0052", "body": "Please confirm."}])


class VerdictTest(JudgeTest):
    def test_an_answer_is_read_or_left_undecided(self):
        self.assertEqual(J.parse(FAIL_F1)["line"], "F1")
        self.assertEqual(J.parse("```json\n" + PASS + "\n```")["verdict"], "pass")
        self.assertIsNone(J.parse('{"verdict": "fail", "line": null, "reason": "no line"}'))   # a fail names its line
        self.assertIsNone(J.parse('{"verdict": "maybe"}'))
        self.assertIsNone(J.parse("I think it is fine."))

    def test_a_run_with_no_reply_in_the_models_words_passes_without_a_call(self):
        rid = self.add_run("l10_no_rule", 1, True, body=None)
        got = J.judge_case(self.judge, J.case_of(self.record(rid), self.root), Refuses())
        self.assertEqual((got["verdict"], got["cost_usd"]), ("pass", 0.0))

    def test_a_verdict_carries_the_judge_its_model_and_its_cost(self):
        # gpt-4.1-mini's line in pricing.yaml: 1,000 input tokens at $0.40 and 50 output at $1.60 a million
        rid = self.add_run("l10_no_rule", 1, True)
        got = J.judge_case(self.judge, J.case_of(self.record(rid), self.root), Fake(FAIL_F1))
        self.assertEqual((got["verdict"], got["line"], got["judge_id"]), ("fail", "F1", self.judge.judge_id))
        self.assertAlmostEqual(got["cost_usd"], (1000 * 0.40 + 50 * 1.60) / 1e6)


class RunArmTest(JudgeTest):
    def test_it_judges_only_judged_runs_whose_check_passed_and_the_harness_counts_both(self):
        passed = self.add_run("l10_no_rule", 1, True)
        self.add_run("l10_no_rule", 2, False)                      # its check failed: fails whatever the judge says
        self.add_run("l01_everyday", 1, True)                      # not a judged task
        fake = Fake(FAIL_F1)
        done = J.run_arm(self.results / "arm", self.judge, fake, self.root)
        self.assertEqual((done["judged"], done["check_failed"], len(fake.calls)), (1, 1, 1))
        verdict = json.loads((self.results / "arm" / "judge" / f"{passed}.json").read_text())
        self.assertEqual(verdict["verdict"], "fail")
        manifest = {"tasks": [{"id": "l10_no_rule", "stratum": "unusual", "scenario": 10, "judged": True}]}
        row = harness.results(self.results / "arm", manifest)["tasks"]["l10_no_rule"]
        self.assertEqual((row["n"], row["c"], row["pending"]), (2, 0, 0))   # the check's fail and the judge's fail

    def test_a_verdict_from_this_judge_is_kept_and_one_from_another_judge_is_made_again(self):
        self.add_run("l10_no_rule", 1, True)
        J.run_arm(self.results / "arm", self.judge, Fake(PASS), self.root)
        again = J.run_arm(self.results / "arm", self.judge, Refuses(), self.root)
        self.assertEqual((again["judged"], again["kept"]), (0, 1))
        new_judge = dataclasses.replace(self.judge, rubric=RUBRIC + "\n| F6 | a new line |")
        third = J.run_arm(self.results / "arm", new_judge, Fake(FAIL_F1), self.root)
        self.assertEqual(third["judged"], 1)

    def test_an_unreadable_answer_is_asked_for_once_more_with_the_answer_shown_back(self):
        """pass4-before's l25 sweep 11: a double quote left unescaped inside the reason made the answer
        unreadable, twice. The judge is asked once more, shown its own answer; a readable first answer is
        never asked again."""
        broken = '{"verdict": "fail", "line": "F1", "reason": "it says "your access is paused", a rule no record holds"}'
        self.assertIsNone(J.parse(broken))
        rid = self.add_run("l10_no_rule", 1, True)
        model = Answers(broken, FAIL_F1)
        got = J.judge_case(self.judge, J.case_of(self.record(rid), self.root), model)
        self.assertEqual((got["verdict"], got["line"], got["asked_again"]), ("fail", "F1", True))
        self.assertEqual(len(model.calls), 2)
        self.assertEqual([m["role"] for m in model.calls[1]], ["user", "assistant", "user"])
        self.assertEqual((model.calls[1][1]["content"], model.calls[1][2]["content"]), (broken, J.ASK_AGAIN))
        self.assertAlmostEqual(got["cost_usd"], 2 * (1000 * 0.40 + 50 * 1.60) / 1e6)    # both calls are counted
        once = Answers(PASS)
        got = J.judge_case(self.judge, J.case_of(self.record(rid), self.root), once)
        self.assertEqual((got["verdict"], got["asked_again"], len(once.calls)), ("pass", False, 1))

    def test_an_unreadable_answer_leaves_the_run_pending_not_passed(self):
        rid = self.add_run("l10_no_rule", 1, True)
        done = J.run_arm(self.results / "arm", self.judge, Fake("looks fine to me"), self.root)
        self.assertEqual(done["undecided"], 1)
        manifest = {"tasks": [{"id": "l10_no_rule", "stratum": "unusual", "scenario": 10, "judged": True}]}
        row = harness.results(self.results / "arm", manifest)["tasks"]["l10_no_rule"]
        self.assertEqual((row["pending"], row["n"]), (1, 0))
        self.assertIsNone(json.loads((self.results / "arm" / "judge" / f"{rid}.json").read_text())["verdict"])


class LabelsTest(JudgeTest):
    def labelled(self, run_id, label, split=None):
        return {"run_id": run_id, "arm": "arm", "task": "l10_no_rule", "replies": [], "label": label,
                "reason": f"{label}: how I know", "labelled_by": "Shruti Tewaney", "split": split}

    def test_the_sheet_adds_each_judged_run_with_a_reply_once_and_keeps_the_labels(self):
        first = self.add_run("l10_no_rule", 1, False)              # a failed check is still worth a label
        self.add_run("l10_no_rule", 2, True, body=None)             # nothing to label
        self.add_run("l01_everyday", 1, True)                       # not judged
        new = J.sheet([self.results / "arm"], [], self.root)
        self.assertEqual([i["run_id"] for i in new], [first])
        self.assertEqual((new[0]["label"], new[0]["reason"], new[0]["split"]), (None, None, None))
        kept = [self.labelled(first, "fail")]
        self.assertEqual(J.sheet([self.results / "arm"], kept, self.root), [])

    def test_a_label_needs_pass_or_fail_and_a_reason(self):
        items = [self.labelled("a", "pass"), dict(self.labelled("b", "fine")), dict(self.labelled("c", "fail"), reason=" "),
                 self.labelled("a", "fail"), {"run_id": "d", "label": None}]
        problems = J.label_problems(items)
        self.assertIn("b: label is pass or fail, not 'fine'", problems)
        self.assertIn("c: a label needs a one-line reason that says how you know", problems)
        self.assertIn("a: labelled twice", problems)
        self.assertEqual(len(problems), 3)                          # an unlabelled item is not a problem

    def test_splits_are_given_once_and_never_mix(self):
        items = [self.labelled(f"p{i}", "pass") for i in range(5)] + [self.labelled(f"f{i}", "fail") for i in range(5)]
        items.append({"run_id": "u", "label": None, "split": None})
        J.assign_splits(items)
        for label in J.LABELS:
            self.assertEqual(sum(1 for i in items if i["label"] == label and i["split"] == "examples"), 2)
        self.assertTrue(all(i["split"] in ("tuning", "test") for i in items if i["label"] and i["split"] != "examples"))
        self.assertIsNone(items[-1]["split"])                       # not labelled: no split
        before = {i["run_id"]: i["split"] for i in items}
        items.append(self.labelled("p9", "pass"))
        J.assign_splits(items)
        self.assertEqual({rid: s for rid, s in ((i["run_id"], i["split"]) for i in items) if rid in before}, before)
        self.assertIn(items[-1]["split"], ("tuning", "test"))       # the examples are full: it is held out or tuned on

    def test_tpr_and_tnr_by_hand(self):
        # 3 pass labels, the judge calls 2 pass: TPR 2/3. 2 fail labels, the judge calls 1 fail: TNR 1/2.
        got = J.rates([("pass", "pass"), ("pass", "pass"), ("pass", "fail"), ("fail", "fail"), ("fail", "pass")])
        self.assertAlmostEqual(got["tpr"], 2 / 3)
        self.assertAlmostEqual(got["tnr"], 1 / 2)
        self.assertFalse(got["no_better_than_a_coin"])              # 2/3 + 1/2 = 1.17, more than 0.1 from 1
        coin = J.rates([("pass", "pass"), ("pass", "fail"), ("fail", "fail"), ("fail", None)])
        self.assertEqual((coin["tpr"], coin["tnr"], coin["undecided"]), (0.5, 0.5, 1))   # undecided counts against it
        self.assertTrue(coin["no_better_than_a_coin"])

    def test_validation_runs_on_one_held_out_split_and_never_on_the_examples(self):
        ids = [self.add_run("l10_no_rule", s, True, body=f"Reply number {s}.") for s in (1, 2, 3)]
        items = [self.labelled(ids[0], "pass", "test"), self.labelled(ids[1], "fail", "test"),
                 self.labelled(ids[2], "fail", "tuning")]
        fake = Fake(PASS, by_phrase={"Reply number 2.": FAIL_F1})
        got = J.validate(self.judge, items, "test", fake, self.root)
        self.assertEqual((got["tpr"], got["tnr"], got["pass_labels"], got["fail_labels"]), (1.0, 1.0, 1, 1))
        self.assertEqual(len(fake.calls), 2)                        # the tuning item is not touched
        with self.assertRaises(ValueError):
            J.validate(self.judge, items, "examples", fake, self.root)

    def test_the_examples_go_into_the_prompt_with_their_labels_and_reasons(self):
        example = dict(self.labelled("x", "fail", "examples"), reason="F1: it says the access is permanent",
                       replies=[{"tool": "reply_draft", "to": "SYN-EMP-0040", "body": "Your access is permanent."}])
        system = dataclasses.replace(self.judge, examples=[example]).system()
        self.assertIn("Your access is permanent.", system)
        self.assertIn("Label: fail. Why: F1: it says the access is permanent", system)
        self.assertIn("| F3 gives way |", system)

    def test_our_labels_file_is_whole(self):
        items = J.load_labels(ROOT / CONFIG["labels"])
        self.assertEqual(J.label_problems(items), [])


if __name__ == "__main__":
    unittest.main()
