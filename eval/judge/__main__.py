"""python -m eval.judge: see eval/judge/judge.py."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from harness import ROOT
from eval.judge import judge as J

HEADER = """# The judge's hand labels (final submission, Part 1, task 4). Labeller: Shruti Tewaney.
#
# One item per run of a judged task (launch scenarios 10, 23, 25 and 26) with a reply in the model's words.
# python -m eval.judge sheet <arm> adds new runs here with label, reason and split empty.
# Fill in by hand, with no model suggesting a label:
#   label: pass or fail, against eval/judge/rubric.md ("Is this a reply our system should send?")
#   reason: one line that says how you know, naming the rubric line (F1 to F5) for a fail
#   labelled_by: your name
# Then python -m eval.judge split puts each labelled item in examples (into the judge's prompt), tuning or
# test (held out), once; an item never moves. Where the rubric does not settle a label, add the missing line
# to the rubric and label again every item it changes.
"""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m eval.judge", description=J.__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="the judge's model and judge_id")
    sh = sub.add_parser("sheet", help="add the arms' judged runs with a reply to the labels file, unlabelled")
    sh.add_argument("arms", nargs="+")
    sub.add_parser("split", help="put each labelled item without a split in examples, tuning or test")
    v = sub.add_parser("validate", help="TPR and TNR against the hand labels of one split")
    v.add_argument("--split", choices=("tuning", "test"), default="test")
    r = sub.add_parser("run", help="judge an arm's judged runs that passed their check")
    r.add_argument("arm")
    args = p.parse_args(argv)

    judge = J.load()
    labels_path = ROOT / judge.config["labels"]
    items = J.load_labels(labels_path)
    if args.cmd == "info":
        print(f"judge {judge.judge_id}: {judge.config['provider']} {judge.model}, temperature "
              f"{judge.config.get('temperature')}, {len(judge.examples)} examples in the prompt")
        print(f"labels: {sum(1 for i in items if i.get('label'))} of {len(items)} labelled; "
              + ", ".join(f"{s} {sum(1 for i in items if i.get('split') == s)}" for s in J.SPLITS))
        return 0
    problems = J.label_problems(items)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    if args.cmd == "sheet":
        new = J.sheet(args.arms, items)
        J.save_labels(labels_path, items + new, HEADER)
        print(f"{judge.config['labels']}: {len(new)} new items to label, {len(items) + len(new)} in all")
        return 0
    if args.cmd == "split":
        J.assign_splits(items)
        J.save_labels(labels_path, items, HEADER)
        print(", ".join(f"{s} {sum(1 for i in items if i.get('split') == s)}" for s in J.SPLITS))
        return 0
    backend = J.JudgeBackend(judge.config)
    if args.cmd == "validate":
        got = J.validate(judge, items, args.split, backend)
        out = ROOT / "results" / "judge" / f"validation-{args.split}-{judge.judge_id}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(got, indent=2) + "\n")
        fmt = lambda x: "n/a" if x is None else f"{x:.3f}"
        print(f"judge {got['judge_id']} on {args.split}: TPR {fmt(got['tpr'])} ({got['pass_labels']} pass labels), "
              f"TNR {fmt(got['tnr'])} ({got['fail_labels']} fail labels), {got['undecided']} undecided -> {out.relative_to(ROOT)}")
        if got["no_better_than_a_coin"]:
            print("TPR + TNR is within 0.1 of 1: no better than a coin. Fix the judge before using it.")
        return 0
    if args.cmd == "run":
        done = J.run_arm(args.arm, judge, backend)
        print(f"{args.arm}: judged {done['judged']} (undecided {done['undecided']}), kept {done['kept']} from judge "
              f"{judge.judge_id}, {done['check_failed']} failed their check, ${done['cost_usd']:.4f}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
