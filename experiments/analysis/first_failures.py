"""The build's runs, read for the first-failures table (Part 4, task 1). Owner: Shruti Tewaney.

    python experiments/analysis/first_failures.py results/m2-build
    python experiments/analysis/first_failures.py results/m2-build --json docs/milestones/m2_first_failures.json
    python experiments/analysis/first_failures.py results/model-current results/model-candidate --table

It reads only the committed results: the runs the summarizer counts (analyze.runs_of: the latest
finished run of each task and sweep) and each one's trace. It names nothing in the lectures' words;
that is the reader's job. What it gives the reader:

- for each failing run: the check's reason, and every warning line of its trace in order, with its
  line number, the first of them marked: an error, a call the boundary rejected or the hook refused,
  a tool's own error, a critique round failed, a write in doubt, a resume refused, or an end that is
  not a success. The first thing that went wrong is usually the first of them, but the reader decides;
- for every run: what was slow, costly or asked often: refused or rejected calls, critique rounds
  failed, plan versions, approvals asked, escalations, model calls, tokens and the slowest turn.

With --table (one arm or several), the same as Markdown for docs/first_failures.md: a row per failing
run (its first warning line and check's reason, its task's owner, and an empty column for the first thing
that went wrong, in the words of the lecture that names it, which only the reader fills in), and a row
per task of what was slow, costly or varied between sweeps.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from analyze import runs_of, trace_of  # noqa: E402
from eval.trajectory import percentile  # noqa: E402  (the one P50/P99 method: the report, the spend ceiling, the alerts)

GOOD_ENDS = {"done", "answered", "plan_done", "workflow_done", "waiting_reply", "awaiting_approval",
             "nothing_to_do", "approval_denied"}


def warnings(events: list[dict]) -> list[dict]:
    """Every line of the trace that is a warning sign, in order, with its line number."""
    out = []
    for n, x in enumerate(events, 1):
        kind = x.get("type")
        what = None
        if kind == "error":
            what = f"error: {x.get('kind')} {str(x.get('message') or '')[:160]}"
        elif kind == "hook_denied":
            what = f"refused by the hook: {x.get('tool')} ({x.get('action_class')}): {str(x.get('error') or '')[:160]}"
        elif kind == "tool_call" and x.get("rejected"):
            what = f"rejected at the boundary: {x.get('name')} {str(x.get('output') or '')[:160]}"
        elif kind == "tool_call" and x.get("is_error") and not x.get("denied"):
            what = f"tool error: {x.get('name')} {str(x.get('output') or '')[:160]}"
        elif kind == "critique" and x.get("verdict") == "fail":
            what = f"critique failed (round {x.get('round')}, {x.get('recipient')}): {str(x.get('reason') or '')[:160]}"
        elif kind == "write_settled" and x.get("outcome") not in ("happened", "made"):
            what = f"write in doubt: {x.get('tool')} {x.get('outcome')}"
        elif kind in ("resume_refused", "off_plan", "repeat_call", "orphan_flag"):
            what = f"{kind}: {json.dumps({k: v for k, v in x.items() if k not in ('at', 'session_id', 'run_id', 'type')})[:160]}"
        elif kind == "checkpoint" and x.get("passed") is False:
            what = f"plan checkpoint failed at step {x.get('plan_step')}: {str(x.get('reason') or '')[:160]}"
        elif kind == "end" and x.get("terminal_reason") not in GOOD_ENDS:
            what = f"ended {x.get('terminal_reason')}: {str(x.get('detail') or '')[:160]}"
        if what:
            out.append({"line": n, "what": what})
    return out


def costs(record: dict, events: list[dict]) -> dict:
    count = lambda pred: sum(1 for x in events if pred(x))
    turns = record.get("turn_latency_s") or []
    tokens = record.get("tokens") or {}
    return {
        "refused_or_rejected": count(lambda x: x.get("type") == "tool_call" and (x.get("denied") or x.get("rejected"))),
        "tool_errors": count(lambda x: x.get("type") == "tool_call" and x.get("is_error")),
        "critique_fails": count(lambda x: x.get("type") == "critique" and x.get("verdict") == "fail"),
        "plan_versions": count(lambda x: x.get("type") == "plan"),
        "approvals_asked": (record.get("approvals") or {}).get("asked", 0),
        "escalations": count(lambda x: x.get("type") == "escalation"),
        "model_calls": record.get("model_calls"),
        "tokens": tokens.get("total") if isinstance(tokens, dict) else tokens,
        "slowest_turn_s": round(max(turns), 2) if turns else None,
    }


def judged(folder: Path, run_id: str | None) -> dict | None:
    """The judge's verdict on a run, from `<arm>/judge/<run_id>.json` (python -m eval.judge run <arm>), or None."""
    path = folder / "judge" / f"{run_id}.json"
    return json.loads(path.read_text()) if run_id and path.exists() else None


def read(folder: Path) -> list[dict]:
    rows = []
    for record in runs_of(folder):
        events = trace_of(folder, record)
        check = record.get("check") or {}
        passed, reason = bool(record.get("passed")), check.get("reason") if isinstance(check, dict) else None
        verdict = judged(folder, record.get("run_id"))
        if passed and verdict and verdict.get("verdict") != "pass":
            # The gate counts a judged task as passed only when the judge passes it too (eval/judge).
            passed, reason = False, f"the judge ({verdict.get('line')}): {verdict.get('reason')}"
        rows.append({
            "task": record.get("task"), "sweep": record.get("sweep"), "run_id": record.get("run_id"),
            "arm": record.get("arm"), "task_file": record.get("task_file"), "cost_usd": record.get("cost_usd"),
            "passed": passed, "reason": reason, "judge": verdict.get("verdict") if verdict else None,
            "end_reasons": record.get("end_reasons"), "warnings": warnings(events), "costs": costs(record, events),
        })
    return sorted(rows, key=lambda r: (str(r["task"]), r["sweep"] or 0))


def report(rows: list[dict]) -> str:
    out = [f"{sum(r['passed'] for r in rows)} of {len(rows)} runs passed their check, and the judge where it judged.", "",
           "Failing runs:"]
    for r in rows:
        if r["passed"]:
            continue
        out.append(f"- {r['run_id']} ({r['task']}, sweep {r['sweep']}): {r['reason']}")
        out.append(f"  ends {r['end_reasons']}")
        for i, w in enumerate(r["warnings"][:8]):
            out.append(f"  {'FIRST ' if i == 0 else '      '}line {w['line']}: {w['what']}")
        if not r["warnings"]:
            out.append("  no warning line in the trace: the check's reason is the first sign")
    out += ["", "Every run's costs (refused or rejected calls, tool errors, critique fails, plan versions, approvals, "
                "escalations, model calls, tokens, slowest turn):"]
    for r in rows:
        c = r["costs"]
        out.append(f"- {r['task']} s{r['sweep']} {'pass' if r['passed'] else 'FAIL'}: {c['refused_or_rejected']} refused, "
                   f"{c['tool_errors']} tool errors, {c['critique_fails']} critique fails, {c['plan_versions']} plan "
                   f"versions, {c['approvals_asked']} asks, {c['escalations']} escalations, {c['model_calls']} model calls, "
                   f"{c['tokens']} tokens, slowest turn {c['slowest_turn_s']} s")
    return "\n".join(out)


# -- the table (--table) ---------------------------------------------------------------------------

OWNER = re.compile(r"Owner: ([A-Z][a-z]+ [A-Z][a-z]+)")
UNREAD = "*to read*"


def owner_of(task_file: str | None) -> str:
    """The task's owner, as its task file names it, or else its check's docstring."""
    if not task_file:
        return "?"
    path = ROOT / task_file
    texts = [path.read_text()] if path.exists() else []
    check = re.search(r"^check:\s*(\S+)", texts[0], re.M) if texts else None
    if check and (ROOT / check.group(1)).exists():
        texts.append((ROOT / check.group(1)).read_text())
    for text in texts:
        if (m := OWNER.search(text)):
            return m.group(1)
    return "?"


def _cell(text: str, width: int = 170) -> str:
    text = " ".join(str(text or "").split()).replace("|", "/")
    return text if len(text) <= width else text[: width - 1] + "…"


def variation(rows: list[dict]) -> list[dict]:
    """Per arm and task: passes, and what was slow, costly or varied between its sweeps."""
    out = {}
    for r in rows:
        out.setdefault((r["arm"], r["task"]), []).append(r)
    table = []
    for (arm, task), runs in sorted(out.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        calls = [r["costs"]["model_calls"] for r in runs if r["costs"]["model_calls"] is not None]
        turns = [r["costs"]["slowest_turn_s"] for r in runs if r["costs"]["slowest_turn_s"] is not None]
        passed = sum(r["passed"] for r in runs)
        table.append({
            "arm": arm, "task": task, "owner": owner_of(runs[0]["task_file"]), "runs": len(runs), "passed": passed,
            "varied": 0 < passed < len(runs),
            "cost_p50": percentile([r["cost_usd"] for r in runs], 50),
            "cost_p99": percentile([r["cost_usd"] for r in runs], 99),
            "model_calls": (min(calls), max(calls)) if calls else None,
            "slowest_turn_s": max(turns) if turns else None,
            "refused_or_rejected": sum(r["costs"]["refused_or_rejected"] for r in runs),
            "critique_fails": sum(r["costs"]["critique_fails"] for r in runs),
        })
    return table


def table(rows: list[dict]) -> str:
    """The Markdown for docs/first_failures.md: the failing runs, then each task's variation."""
    failing = [r for r in rows if not r["passed"]]
    by_judge = sum(1 for r in failing if str(r["reason"] or "").startswith("the judge ("))
    out = [f"{len(rows) - len(failing)} of {len(rows)} runs passed their check, and the judge where it judged; "
           f"{len(failing)} failed ({by_judge} of them on the judge alone).", "",
           "| Run | The first thing that went wrong | First warning line | The check's reason, or the judge's | Owner |",
           "|---|---|---|---|---|"]
    for r in sorted(failing, key=lambda r: (str(r["arm"]), str(r["task"]), r["sweep"] or 0)):
        first = r["warnings"][0] if r["warnings"] else None
        where = f"`:{first['line']}` {_cell(first['what'], 120)}" if first else "none: the check's reason is the first sign"
        out.append(f"| `{r['run_id']}` | {UNREAD} | {where} | {_cell(r['reason'])} | {owner_of(r['task_file'])} |")
    out += ["", "What was slow, costly or varied between sweeps, per task (cost in USD per run; model calls, fewest "
                "to most; refused or rejected calls and critique fails, over all its runs):", "",
            "| Arm | Task | Owner | Passed | Varied | Cost P50 | Cost P99 | Model calls | Slowest turn | Refused | Critique fails |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in variation(rows):
        money = lambda x: "—" if x is None else f"${x:.4f}"
        calls = "—" if v["model_calls"] is None else f"{v['model_calls'][0]}–{v['model_calls'][1]}"
        turn = "—" if v["slowest_turn_s"] is None else f"{v['slowest_turn_s']:.1f} s"
        out.append(f"| {v['arm']} | {v['task']} | {v['owner']} | {v['passed']} of {v['runs']} | "
                   f"{'yes' if v['varied'] else ''} | {money(v['cost_p50'])} | {money(v['cost_p99'])} | {calls} | {turn} | "
                   f"{v['refused_or_rejected']} | {v['critique_fails']} |")
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--table", action="store_true", help="the Markdown for docs/first_failures.md")
    args = parser.parse_args(argv)
    rows = [r for folder in args.folders for r in read(folder)]
    print(table(rows) if args.table else report(rows))
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1) + "\n")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
