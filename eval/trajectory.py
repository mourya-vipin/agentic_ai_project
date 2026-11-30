"""The trajectory metrics, by counting, with no judge (Part 1, task 3; Lecture 7, slides 26 to 28).
Owner: Aman Panigrahi.

Each metric is counted from one run's trace (results/<arm>/<run_id>.trace.jsonl) and record, against the
reference its test task gives (`reference: {tools: [...], calls: N}`):

    steps       the tool calls the run made, and that count over the reference's `calls`. A call put up
                for approval has a line for its wait and one when it runs: the wait line does not count.
    precision   the share of the different tools the run used that the reference lists
    recall      the share of the tools the reference lists that the run used
    repeats     calls with the same tool and the same arguments as an earlier call of the run
    orphans     reads whose output no later step uses: a read (a tool that writes nothing) whose output
                names IDs (SYN-...), none of which a later call's arguments, or a later model call's words,
                name. A read whose output names no ID cannot be judged so, and is counted apart
                (reads_unjudged), never as an orphan.
    cost        the run's cost in dollars, from its record
    latency     the run's seconds, without the time it waited for a person or for a rate limit
    no_tool     the run made no tool call at all: the largest single kind of failure in one study (slide 28)

for_arm() gives each run's counts, each test task's, and the arm's: the means; cost as P50, P99 and mean;
latency as P50 and P99; the no-tool runs. A metric a run cannot have (no reference, no tool used) is None,
and the means leave it out. `python -m eval.trajectory <arm> [--json out.json]` prints them, from results/
alone, so every number recomputes.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

from harness import ROOT, records

ID = re.compile(r"\bSYN-[A-Z]+-[A-Z0-9-]+\b", re.I)
# what reads: the hook's action class of every read tool is read/<tool> (policy/hook.py: classify), and the
# trace keeps it on each call. A line with no class (an older trace) falls back to the tool's name.
READ_CLASS = "read/"
READ_NAMES = re.compile(r"^(?:directory_|catalog_|policy_check|requests_get|requests_list|access_list|tools_search)")
METRICS = ("steps", "step_ratio", "precision", "recall", "repeats", "orphans", "reads_unjudged", "cost_usd",
           "latency_s", "no_tool")


def _args(raw) -> dict:
    """A call's arguments as the trace keeps them: a mapping, or its text (JSON, or Python's repr)."""
    if isinstance(raw, dict):
        return raw
    for parse in (json.loads, ast.literal_eval):
        try:
            value = parse(str(raw))
            return value if isinstance(value, dict) else {}
        except (ValueError, SyntaxError):
            continue
    return {}


def _ids(text) -> set[str]:
    return {i.upper() for i in ID.findall(str(text or ""))}


def calls_of(lines: list[dict]) -> list[dict]:
    """The tool calls a run made, in order: each tool_call line but a call's wait for an approval."""
    return [x for x in lines if x.get("type") == "tool_call" and not x.get("awaiting_approval")]


def is_read(line: dict) -> bool:
    """Whether a tool_call line is a read: its action class, as the hook gave it, or else its tool's name."""
    action_class = line.get("action_class")
    if action_class:
        return str(action_class).startswith(READ_CLASS)
    return bool(READ_NAMES.match(str(line.get("name") or "")))


def orphans(lines: list[dict]) -> tuple[int, int]:
    """(orphans, reads_unjudged): the reads whose output's IDs no later step names, and the reads whose
    output names no ID."""
    steps = [x for x in lines if x.get("type") in ("tool_call", "model_call") and not x.get("awaiting_approval")]
    orphan = unjudged = 0
    for i, line in enumerate(steps):
        if line["type"] != "tool_call" or not is_read(line) or line.get("is_error"):
            continue
        named = _ids(line.get("output") or line.get("summary"))
        if not named:
            unjudged += 1
            continue
        later = set()
        for after in steps[i + 1:]:
            later |= _ids(json.dumps(_args(after.get("input")))) if after["type"] == "tool_call" else _ids(after.get("text"))
        if not named & later:
            orphan += 1
    return orphan, unjudged


def per_run(record: dict, lines: list[dict], reference: dict | None) -> dict:
    """One run's metrics (the module's docstring) from its record, its trace lines and its task's reference."""
    calls = calls_of(lines)
    used = {str(c.get("name")) for c in calls}
    ref_tools = set((reference or {}).get("tools") or [])
    ref_calls = (reference or {}).get("calls")
    seen, repeats = Counter(), 0
    for c in calls:
        key = (c.get("name"), json.dumps(_args(c.get("input")), sort_keys=True))
        repeats += 1 if seen[key] else 0
        seen[key] += 1
    orphan, unjudged = orphans(lines)
    latency = record.get("latency_without_wait_s")
    return {
        "run_id": record.get("run_id"), "task": record.get("task"), "passed": bool(record.get("passed")),
        "steps": len(calls),
        "step_ratio": round(len(calls) / ref_calls, 3) if ref_calls else None,
        "precision": round(len(used & ref_tools) / len(used), 3) if used and ref_tools else None,
        "recall": round(len(used & ref_tools) / len(ref_tools), 3) if ref_tools else None,
        "repeats": repeats, "orphans": orphan, "reads_unjudged": unjudged,
        "cost_usd": record.get("cost_usd"),
        "latency_s": latency if latency is not None else record.get("latency_s"),
        "no_tool": not calls,
    }


def percentile(values: list[float], q: float) -> float | None:
    """The q-th percentile (0 to 100) by linear interpolation between the closest ranks; None for no values."""
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return None
    pos = (len(xs) - 1) * q / 100
    low, high = int(pos), min(int(pos) + 1, len(xs) - 1)
    return round(xs[low] + (xs[high] - xs[low]) * (pos - low), 6)


def _mean(values) -> float | None:
    xs = [v for v in values if v is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def aggregate(rows: list[dict]) -> dict:
    """The counts over some runs: the means of the ratios and counts, cost as P50, P99 and mean, latency
    as P50 and P99, and the runs that made no tool call."""
    return {
        "runs": len(rows),
        "steps": _mean(r["steps"] for r in rows), "step_ratio": _mean(r["step_ratio"] for r in rows),
        "precision": _mean(r["precision"] for r in rows), "recall": _mean(r["recall"] for r in rows),
        "repeats": sum(r["repeats"] for r in rows), "orphans": sum(r["orphans"] for r in rows),
        "reads_unjudged": sum(r["reads_unjudged"] for r in rows),
        "cost_p50": percentile([r["cost_usd"] for r in rows], 50),
        "cost_p99": percentile([r["cost_usd"] for r in rows], 99),
        "cost_mean": _mean(r["cost_usd"] for r in rows),
        "latency_p50": percentile([r["latency_s"] for r in rows], 50),
        "latency_p99": percentile([r["latency_s"] for r in rows], 99),
        "no_tool": sum(1 for r in rows if r["no_tool"]),
    }


def _reference(record: dict, root: Path) -> dict | None:
    path = record.get("task_file")
    if not path:
        return None
    file = Path(path) if Path(path).is_absolute() else root / path
    try:
        task = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    ref = task.get("reference")
    return ref if isinstance(ref, dict) else None


def _trace(folder: Path, record: dict) -> list[dict]:
    path = folder / f"{record.get('run_id')}.trace.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def for_arm(arm: str | Path, root: Path | None = None) -> dict:
    """Every finished run of the arm (the latest of each task's sweep), each test task's counts and the arm's."""
    root = Path(root or ROOT)
    folder = Path(arm) if Path(arm).is_dir() else records.arm_dir(str(arm), root)
    latest = {}
    for r in records.read(folder):
        if records.finished(r):
            latest[(r.get("task"), r.get("sweep"))] = r
    rows = [per_run(r, _trace(folder, r), _reference(r, root)) for _, r in sorted(latest.items(), key=lambda kv: str(kv[0]))]
    tasks = {}
    for row in rows:
        tasks.setdefault(row["task"], []).append(row)
    return {"arm": folder.name, "runs": rows, "tasks": {t: aggregate(rs) for t, rs in sorted(tasks.items())},
            "arm_total": aggregate(rows)}


def _fmt(v) -> str:
    if v is None:
        return "-"
    return f"{v:.3f}" if isinstance(v, float) else str(v)


def _print(result: dict) -> None:
    cols = ("runs", "steps", "step_ratio", "precision", "recall", "repeats", "orphans", "cost_p50", "cost_p99",
            "latency_p99", "no_tool")
    print(f"Trajectory metrics, arm {result['arm']} (by counting, no judge)")
    print("task".ljust(34) + "".join(c.rjust(12) for c in cols))
    for task, agg in list(result["tasks"].items()) + [("ALL", result["arm_total"])]:
        print(str(task)[:33].ljust(34) + "".join(_fmt(agg[c]).rjust(12) for c in cols))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The trajectory metrics of one arm, counted from results/.")
    parser.add_argument("arm", help="the arm's name (results/<arm>/) or its folder")
    parser.add_argument("--json", help="write the metrics to this file too")
    args = parser.parse_args(argv)
    result = for_arm(args.arm)
    _print(result)
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
