"""The long session's numbers, per arm (M2.md, Part 1, task 6: the table of s01's arms), from the run
records and the traces beside them, so that every number in that table recomputes from results/.
Owner: Shruti Tewaney.

    python experiments/analysis/session.py results/release-final
    python experiments/analysis/session.py results/s01-long results/s01-compaction ... --json out.json

Per arm, over its s01 runs (tasks/sessions/s01_operator_day.yaml):

- passed: runs whose check passed, of the arm's s01 runs;
- tokens a run: the lowest and highest of each record's tokens.total;
- largest call: the most tokens of any `context` line, by `assemble`'s count, against the budget;
- compaction: the runs with a `compaction` line, the stages they ran, and the range of
  tokens_before and of tokens_after over those lines;
- notes left out: the `context` lines whose left_out names the notes for the budget (not a plan
  step's fill call, which never gets them), and the runs they are in.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

TASK = "s01_operator_day"
NOT_FOR_BUDGET = "a plan step is filled from its own steps' results"


def _lines(trace: Path):
    with trace.open() as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def arm(folder: Path) -> dict:
    records = sorted(p for p in folder.glob(f"*{TASK}*.json"))
    runs, passed, totals, largest, budget = 0, 0, [], 0, None
    compacted_runs, stages, before, after = 0, set(), [], []
    notes_calls, notes_runs = 0, 0
    commits = set()
    for path in records:
        record = json.loads(path.read_text())
        if record.get("free"):
            continue
        runs += 1
        passed += bool(record.get("passed"))
        totals.append(record["tokens"]["total"])
        commits.add((record.get("commit") or "")[:7])
        trace = path.with_suffix(".trace.jsonl")
        compacted, left = False, 0
        for d in _lines(trace) if trace.exists() else ():
            if d.get("type") == "context":
                largest = max(largest, d.get("tokens") or 0)
                budget = d.get("budget", budget)
                left += sum(1 for x in d.get("left_out") or []
                            if x.get("what") == "notes" and x.get("why") != NOT_FOR_BUDGET)
            elif d.get("type") == "compaction":
                compacted = True
                stages.update(d.get("stages") or [])
                before.append(d["tokens_before"])
                after.append(d["tokens_after"])
        compacted_runs += compacted
        notes_calls += left
        notes_runs += bool(left)
    return {"arm": folder.name, "commits": sorted(commits), "runs": runs, "passed": passed,
            "tokens_a_run": [min(totals), max(totals)] if totals else None,
            "largest_call": largest, "budget": budget,
            "compacted_runs": compacted_runs, "stages": sorted(stages),
            "tokens_before": [min(before), max(before)] if before else None,
            "tokens_after": [min(after), max(after)] if after else None,
            "notes_left_out_calls": notes_calls, "notes_left_out_runs": notes_runs}


def _range(r):
    return f"{r[0]:,}–{r[1]:,}" if r else "—"


def show(a: dict) -> str:
    compaction = (f"in {a['compacted_runs']} of {a['runs']}: {', '.join(a['stages'])}, "
                  f"{_range(a['tokens_before'])} to {_range(a['tokens_after'])}") if a["compacted_runs"] else "none"
    notes = (f"{a['notes_left_out_calls']} call(s), in {a['notes_left_out_runs']} run(s)"
             if a["notes_left_out_calls"] else "none")
    return (f"| `{a['arm']}`, {', '.join(a['commits'])}, {a['runs']} runs | {a['passed']} of {a['runs']} "
            f"| {_range(a['tokens_a_run'])} | {a['largest_call']:,} (budget {a['budget']:,}) | {compaction} | {notes} |")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("arms", nargs="+", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    rows = [arm(p) for p in args.arms]
    print("| Arm | Passed | Tokens a run | Largest call | Compaction | Notes left out |")
    print("|---|---|---|---|---|---|")
    for a in rows:
        print(show(a))
    if args.json:
        args.json.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
