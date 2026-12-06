"""Pass 2's numbers, per arm: what the ledger entry and the table of passes give that the
summarizer does not (Part 4). Owner: Shruti Tewaney.

    python experiments/analysis/pass2.py results/pass2-before results/pass2-after
    python experiments/analysis/pass2.py results/pass2-before results/pass2-after --json docs/milestones/m2_pass2.json

It counts the runs the summarizer counts (analyze.runs_of: the latest finished run of each
task and sweep) and prints, per arm, each run and then the median of the arm:

- passed; model calls; plan versions, revisions and failed checkpoints; the legal hold's
  proposals (access_propose_change calls that returned a pending ID);
- critique rounds failed;
- wrong wirings: in the plan version that ran, each removal proposal (access_propose_change) that a note to
  someone other than its employee's manager sees, or that no note to that manager sees. A note sees a step
  in its depends_on, or one those steps depend on, as the executor fills it. The managers are the seeded
  directory's, with any change the run's task file makes to it (sandbox/base_data.py);
- tokens, uncached tokens (all but cache reads, as analyze.py counts them) and cost;
- the run's turn (turn_latency_s; a run with several turns gives their median).

Then, for the two arms given, after minus before at the median, and as a share of before.
It reads results/ only and spends no tokens.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from analyze import one_run, runs_of, trace_of  # noqa: E402

MEASURES = ("model_calls", "plans", "revisions", "failed_checkpoints", "proposals", "wrong_wirings",
            "critique_failed", "tokens", "uncached", "cost", "turn_s")
NOTE_TOOLS = ("reply_send", "reply_draft")      # a note to a manager, as the planner writes it (planner.SENDS)


def _proposals(events: list[dict]) -> int:
    count = 0
    for e in events:
        if e.get("type") != "tool_call" or e.get("name") != "access_propose_change" or e.get("is_error"):
            continue
        if "pending_id" in str(e.get("output") or ""):
            count += 1
    return count


def managers(task_file: str | None = None) -> dict[str, str | None]:
    """Each employee's manager: the seeded directory's, with the task's input applied where it sets one."""
    from sandbox import base_data
    out = {p["id"]: p.get("manager_id") for p in base_data.people()}
    path = ROOT / task_file if task_file else None
    if path and path.exists():
        import yaml
        given = (yaml.safe_load(path.read_text()) or {}).get("input") or {}
        for change in given if isinstance(given, list) else [given]:
            if (isinstance(change, dict) and change.get("table") == "employees"
                    and "manager_id" in (change.get("set") or {})):
                out[str(change.get("id"))] = change["set"]["manager_id"]
    return out


def _args(step: dict) -> dict:
    try:
        value = json.loads(step.get("args_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def wrong_wirings(events: list[dict], manager_of: dict[str, str | None]) -> list[dict]:
    """The removal proposals the plan that ran wired under the wrong manager's note, or under none of the
    right manager's: [{"step", "employee_id", "manager_id", "under"}], "under" being the recipients of the
    notes that see it. A note whose recipient is not an ID is not read."""
    plans = [e["plan"] for e in events if e.get("type") == "plan" and isinstance(e.get("plan"), dict)]
    if not plans:
        return []
    steps = {s.get("id"): s for s in plans[-1].get("steps") or [] if isinstance(s, dict)}

    def seen_by(step_id) -> set:
        seen, todo = set(), list(steps.get(step_id, {}).get("depends_on") or [])
        while todo:
            n = todo.pop()
            if n not in seen and n in steps:
                seen.add(n)
                todo += list(steps[n].get("depends_on") or [])
        return seen

    notes = []
    for sid, s in steps.items():
        recipient = str(_args(s).get("recipient_employee_id") or "").upper()
        if s.get("tool") in NOTE_TOOLS and recipient.startswith("SYN-EMP-"):
            notes.append((recipient, seen_by(sid)))
    wrong = []
    for sid, s in steps.items():
        a = _args(s)
        if s.get("tool") != "access_propose_change" or str(a.get("action", "")).lower() != "revoke":
            continue
        employee = str(a.get("employee_id") or "").upper()
        manager = manager_of.get(employee)
        under = sorted({r for r, seen in notes if sid in seen})
        if any(r != manager for r in under) or manager not in under:
            wrong.append({"step": sid, "employee_id": employee, "manager_id": manager, "under": under})
    return wrong


def run_row(record: dict, events: list[dict]) -> dict:
    r = one_run(record, events)
    return {"run_id": r["run_id"], "passed": r["passed"], "model_calls": r["model_calls"], "plans": r["plans"],
            "revisions": r["revisions"], "failed_checkpoints": r["failed_checkpoints"],
            "proposals": _proposals(events),
            "wrong_wirings": len(wrong_wirings(events, managers(record.get("task_file")))),
            "critique_failed": r["critique_failed"], "tokens": r["tokens"],
            "uncached": r["uncached"], "cost": r["cost"],
            "turn_s": statistics.median(r["turns"]) if r["turns"] else None}


def arm(folder: Path) -> dict:
    rows = [run_row(rec, trace_of(folder, rec)) for rec in runs_of(folder)]
    median = {m: statistics.median([r[m] for r in rows if r[m] is not None]) if rows else None for m in MEASURES}
    return {"arm": folder.name, "runs": rows, "passed": sum(r["passed"] for r in rows), "median": median,
            "tokens_total": sum(r["tokens"] for r in rows), "cost_total": round(sum(r["cost"] for r in rows), 6)}


def _fmt(m: str, v) -> str:
    if v is None:
        return "n/a"
    if m == "cost":
        return f"${v:.4f}"
    if m == "turn_s":
        return f"{v:.1f} s"
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"


def report(arms: list[dict]) -> str:
    out = []
    for a in arms:
        out += [f"## {a['arm']}: {a['passed']} of {len(a['runs'])} passed; {a['tokens_total']:,} tokens, "
                f"${a['cost_total']:.4f} for the arm", "",
                "| Run | Passed | " + " | ".join(MEASURES) + " |", "|---" * (len(MEASURES) + 2) + "|"]
        for r in a["runs"]:
            out.append(f"| {r['run_id']} | {'yes' if r['passed'] else 'no'} | "
                       + " | ".join(_fmt(m, r[m]) for m in MEASURES) + " |")
        out += ["| median | | " + " | ".join(_fmt(m, a["median"][m]) for m in MEASURES) + " |", ""]
    if len(arms) == 2:
        before, after = arms[0]["median"], arms[1]["median"]
        out.append(f"After minus before, at the median ({arms[1]['arm']} - {arms[0]['arm']}):")
        for m in MEASURES:
            if before[m] is None or after[m] is None:
                continue
            share = f" ({(after[m] - before[m]) / before[m]:+.0%})" if before[m] else ""
            out.append(f"- {m}: {_fmt(m, before[m])} -> {_fmt(m, after[m])}{share}")
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("arms", nargs="+", type=Path)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    arms = [arm(folder) for folder in args.arms]
    print(report(arms))
    if args.json:
        args.json.write_text(json.dumps(arms, indent=1) + "\n")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
