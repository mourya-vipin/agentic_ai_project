"""The accuracy-cost plot (Lecture 7, slide 54; Part 4, task 3): every configuration of the re-runs, and the
cheapest one no other beats on both accuracy and cost that still meets the accuracy the task needs.
Owner: Vipin Mourya.

    python experiments/analysis/plot.py results/pass8-before results/pass8-after --k 3 --need 0.8 \\
        --out docs/accuracy_cost.svg --json docs/accuracy_cost.json

It reads only committed results: per arm, the runs the summarizer counts (analyze.runs_of: the latest
finished run of each task and sweep). For each arm, its configuration:

- accuracy: pass^k averaged over tasks (eval/stats.py: over_tasks), counted, never pass@1 to the kth power;
  with --k 1 it is each task's pass rate, averaged over tasks. A run of a task marked `judged: true` passes only if
  its check passed and the judge said pass (results/<arm>/judge/<run_id>.json); with no verdict yet it is pending and
  counts on neither side, as the golden set's harness counts it (eval/harness.py: results);
- cost: the dollars of a run (each record's cost_usd) as its mean, P50 and P99 (the brief's cost signals are never a
  mean alone; with about 33 runs an arm, P99 sits near its dearest run, so the run count is shown with it), and the
  mean tokens of a run. An arm with a model call that had no price is refused: its cost is unknown, not $0.

The frontier and the choice compare one of the three costs (--cost, the mean by default: what an arm costs to run, on
average, over many runs; p99 compares the dear tail instead).

Every arm must have run the same tasks, or their accuracies would average over different sets.

A configuration is dominated when another has at least its accuracy at no more cost, and is better in one.
The choice is the cheapest undominated configuration whose accuracy meets --need, or none. It prints the
table, and writes an SVG (no plotting package: the requirements stay as they are) and, with --json, the
numbers. A configuration is an arm; --label names it (one per folder, in order) where the folder name will not do.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from analyze import runs_of  # noqa: E402
from eval import stats  # noqa: E402

# the reference palette's first two categorical slots, validated all-pairs in both modes (the dataviz method)
LIGHT = {"surface": "#ffffff", "text": "#191919", "muted": "#666666", "grid": "#e6e6e6",
         "frontier": "#257de0", "dominated": "#f47230"}
DARK = {"surface": "#191919", "text": "#efefef", "muted": "#9c9c9c", "grid": "#333333",
        "frontier": "#338ced", "dominated": "#e76624"}


# which cost the frontier and the choice compare: --cost's value -> the configuration's field, and its words
COSTS = {"mean": ("cost_per_run", "mean"), "p50": ("cost_p50", "P50"), "p99": ("cost_p99", "P99")}


def percentile(values: list[float], q: int) -> float:
    """The q-th percentile (1 to 99), interpolated between the runs on either side of it ("inclusive", so it never
    lies outside the runs measured); one run is its own percentile."""
    if not values:
        raise ValueError("no values")
    if len(values) == 1:
        return float(values[0])
    return statistics.quantiles(values, n=100, method="inclusive")[q - 1]


def judged(record: dict, seen: dict[str, bool]) -> bool:
    """Whether the record's task file marks the task `judged: true`. A task file that cannot be read is not judged."""
    task_file = record.get("task_file")
    if not task_file:
        return False
    if task_file not in seen:
        try:
            seen[task_file] = bool((yaml.safe_load((ROOT / task_file).read_text()) or {}).get("judged"))
        except (OSError, yaml.YAMLError):
            seen[task_file] = False
    return seen[task_file]


def verdict(folder: Path, run_id: str) -> str | None:
    """The judge's verdict on a run, "pass" or "fail", or None while there is none."""
    path = Path(folder) / "judge" / f"{run_id}.json"
    if not path.exists():
        return None
    found = json.loads(path.read_text()).get("verdict")
    return found if found in ("pass", "fail") else None


def configuration(folder: Path, k: int, label: str | None = None) -> dict:
    """One arm's accuracy and cost, from the runs the summarizer counts, the judge's verdicts folded in."""
    runs = runs_of(folder)
    if not runs:
        raise ValueError(f"{folder}: no finished runs")
    by_task: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    seen: dict[str, bool] = {}
    pending = 0
    for record in runs:
        passed = bool(record.get("passed"))
        if passed and judged(record, seen):
            said = verdict(folder, record["run_id"])
            if said is None:                     # pending: on neither side, as the golden set's harness counts it
                pending += 1
                continue
            passed = said == "pass"
        by_task[record["task"]][0] += 1
        by_task[record["task"]][1] += passed
    least = min(n for n, _ in by_task.values())
    if k > least:
        raise ValueError(f"{folder}: k={k}, but a task has only {least} run(s)")
    unpriced = sum(int(r.get("unpriced_calls") or 0) for r in runs)
    if unpriced:
        # a call with no price counts $0, so the arm would look cheaper than it is, and could be chosen for it
        raise ValueError(f"{folder}: {unpriced} model call(s) had no price, so its cost is unknown")
    accuracy = stats.over_tasks({t: (n, c) for t, (n, c) in by_task.items()}, k)[1]
    costs = [float(r.get("cost_usd") or 0.0) for r in runs]
    tokens = [int((r.get("tokens") or {}).get("total", 0)) if isinstance(r.get("tokens"), dict) else int(r.get("tokens") or 0)
              for r in runs]                          # a record keeps its tokens by kind, with their total
    return {"name": label or Path(folder).name, "folder": str(folder), "runs": len(runs), "tasks": len(by_task),
            "task_ids": sorted(by_task),
            "passed": sum(c for _, c in by_task.values()), "pending": pending, "k": k, "accuracy": round(accuracy, 4),
            "cost_per_run": round(sum(costs) / len(costs), 6), "cost_p50": round(percentile(costs, 50), 6),
            "cost_p99": round(percentile(costs, 99), 6), "tokens_per_run": round(sum(tokens) / len(tokens))}


def same_tasks(configs: list[dict]) -> None:
    """Every configuration ran the same tasks, or their accuracies average over different sets and do not compare."""
    first = configs[0] if configs else None
    for c in configs[1:]:
        if c.get("task_ids") != first.get("task_ids"):
            only = sorted(set(first["task_ids"]) ^ set(c["task_ids"]))
            raise ValueError(f"{first['name']} and {c['name']} ran different tasks ({', '.join(only[:5])}"
                             f"{', ...' if len(only) > 5 else ''}), so their accuracies do not compare")


def mark_frontier(configs: list[dict], cost: str = "mean") -> list[dict]:
    """Each configuration with `undominated`: no other has at least its accuracy at no more cost, better in one."""
    key = COSTS[cost][0]
    for a in configs:
        a["undominated"] = not any(
            b is not a and b["accuracy"] >= a["accuracy"] and b[key] <= a[key]
            and (b["accuracy"] > a["accuracy"] or b[key] < a[key]) for b in configs)
    return configs


def choose(configs: list[dict], need: float | None, cost: str = "mean") -> dict | None:
    """The cheapest undominated configuration that meets the accuracy needed (any, without a need)."""
    key = COSTS[cost][0]
    fit = [c for c in configs if c.get("undominated") and (need is None or c["accuracy"] >= need)]
    return min(fit, key=lambda c: (c[key], -c["accuracy"])) if fit else None


def table(configs: list[dict], chosen: dict | None, need: float | None, cost: str = "mean") -> str:
    k = configs[0]["k"] if configs else 1
    key, words = COSTS[cost]
    head = (f"| Configuration | Runs | Passed | {'pass^' + str(k) if k > 1 else 'pass rate'} | $ a run, mean | "
            "$ a run, P50 | $ a run, P99 | Tokens a run | Undominated |")
    rows = [head, "|---|---|---|---|---|---|---|---|---|"]
    for c in sorted(configs, key=lambda c: c[key]):
        mark = "yes" + (" (the choice)" if c is chosen else "") if c["undominated"] else "no"
        rows.append(f"| {c['name']} | {c['runs']} | {c['passed']} | {c['accuracy']:.3f} | {c['cost_per_run']:.4f} | "
                    f"{c['cost_p50']:.4f} | {c['cost_p99']:.4f} | {c['tokens_per_run']:,} | {mark} |")
    rows.append("")
    for c in configs:
        if c.get("pending"):
            rows.append(f"{c['name']}: {c['pending']} judged run(s) with no verdict yet, counted on neither side.")
    rows.append(f"Undominated and the choice compare each run's cost as its {words}.")
    rows.append(f"Accuracy needed: {need:.2f}." if need is not None else "No accuracy needed was given.")
    rows.append(f"The choice: {chosen['name']}, the cheapest undominated configuration that meets it."
                if chosen else "No undominated configuration meets it.")
    return "\n".join(rows)


def svg(configs: list[dict], chosen: dict | None, need: float | None, title: str, cost: str = "mean") -> str:
    """The plot, as static SVG: cost across, accuracy up; undominated configurations joined in cost order."""
    w, h, left, right, top, bottom = 760, 440, 70, 190, 56, 56
    pw, ph = w - left - right, h - top - bottom
    key, cost_words = COSTS[cost]
    costs = [c[key] for c in configs]
    c_step = _step((max(costs) * 1.15 or 1.0) / 4)       # round ticks: $0.002, not $0.0029
    lo_c, hi_c = 0.0, math.ceil(max(costs) * 1.15 / c_step - 1e-9) * c_step or c_step * 4
    accs = [c["accuracy"] for c in configs] + ([need] if need is not None else [])
    lo_a = max(0.0, math.floor((min(accs) - 0.05) * 20) / 20)       # the axis on steps of 0.05
    hi_a = min(1.0, math.ceil((max(accs) + 0.025) * 20) / 20)
    if hi_a - lo_a < 0.2:
        lo_a = max(0.0, hi_a - 0.2)
    a_step = _step((hi_a - lo_a) / 4)                    # and both ends on a tick, so the axis has its baseline
    lo_a = max(0.0, math.floor(lo_a / a_step + 1e-9) * a_step)
    hi_a = min(1.0, math.ceil(hi_a / a_step - 1e-9) * a_step)

    def x(v): return left + (v - lo_c) / (hi_c - lo_c) * pw
    def y(v): return top + (1 - (v - lo_a) / (hi_a - lo_a)) * ph

    k = configs[0]["k"] if configs else 1
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
           f'aria-label="{escape(title)}">',
           "<style>",
           _rules(LIGHT),
           "@media (prefers-color-scheme: dark){" + _rules(DARK) + "}",
           "</style>",
           '<rect class="surface" width="100%" height="100%"/>',
           f'<text x="{left}" y="28" font-size="16" font-weight="600">{escape(title)}</text>']
    for av in _ticks(lo_a, hi_a, a_step):              # recessive grid and axis labels, on round values
        out.append(f'<line class="grid" x1="{left}" x2="{left + pw}" y1="{y(av):.1f}" y2="{y(av):.1f}"/>')
        out.append(f'<text class="muted" x="{left - 8}" y="{y(av) + 4:.1f}" font-size="12" text-anchor="end">{av:.2f}</text>')
    places = max(0, -math.floor(math.log10(c_step) + 1e-9)) + (1 if round(c_step / 10 ** math.floor(math.log10(c_step)), 6) == 2.5 else 0)
    for cv in _ticks(lo_c, hi_c, c_step):
        out.append(f'<text class="muted" x="{x(cv):.1f}" y="{top + ph + 20}" font-size="12" text-anchor="middle">${cv:.{places}f}</text>')
    out.append(f'<text class="muted" x="{left + pw / 2}" y="{h - 12}" font-size="12" text-anchor="middle">cost of a run, {cost_words} (USD)</text>')
    out.append(f'<text class="muted" x="16" y="{top + ph / 2}" font-size="12" text-anchor="middle" '
               f'transform="rotate(-90 16 {top + ph / 2})">{"pass^" + str(k) + " over tasks" if k > 1 else "pass rate over tasks"}</text>')
    if need is not None:
        out.append(f'<line class="need" x1="{left}" x2="{left + pw}" y1="{y(need):.1f}" y2="{y(need):.1f}"/>')
        out.append(f'<text class="muted" x="{left + pw + 6}" y="{y(need) + 4:.1f}" font-size="12">needed {need:.2f}</text>')
    front = sorted((c for c in configs if c["undominated"]), key=lambda c: c[key])
    if len(front) > 1:
        out.append('<polyline class="line" points="' + " ".join(f"{x(c[key]):.1f},{y(c['accuracy']):.1f}"
                                                               for c in front) + '"/>')
    lx, ly = left + pw + 24, top + 8                     # legend: two kinds, so it is always present
    placed = [(lx - 8, ly - 10, lx + 110, ly + 22 + 10)]  # label boxes so far: (x0, y0, x1, y1); the legend's first
    if need is not None:
        placed.append((left + pw + 4, y(need) - 10, left + pw + 100, y(need) + 6))   # and "needed"
    for c in sorted(configs, key=lambda c: c[key]):   # each dot labelled (the relief rule), with a title
        cx, cy = x(c[key]), y(c["accuracy"])
        kind = "frontier" if c["undominated"] else "dominated"
        out.append(f'<g><title>{escape(c["name"])}: {c["accuracy"]:.3f}; a run ${c["cost_per_run"]:.4f} mean, '
                   f'${c["cost_p50"]:.4f} P50, ${c["cost_p99"]:.4f} P99; {c["tokens_per_run"]:,} tokens a run; '
                   f'{c["passed"]} of {c["runs"]} runs passed</title>'
                   f'<circle class="{kind}" cx="{cx:.1f}" cy="{cy:.1f}" r="6"/></g>')
        words = c["name"] + (" (the choice)" if c is chosen else "")
        width = 6.6 * len(words)
        for dx, dy, anchor in ((10, -8, "start"), (10, 18, "start"), (-10, -8, "end"), (-10, 18, "end")):
            x0 = cx + dx if anchor == "start" else cx + dx - width
            box = (x0, cy + dy - 12, x0 + width, cy + dy + 2)
            if not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in placed):
                break
        placed.append(box)
        out.append(f'<text x="{cx + dx:.1f}" y="{cy + dy:.1f}" font-size="12" text-anchor="{anchor}">{escape(words)}</text>')
    for i, (kind, words) in enumerate((("frontier", "undominated"), ("dominated", "dominated"))):
        out.append(f'<circle class="{kind}" cx="{lx}" cy="{ly + i * 22}" r="6"/>')
        out.append(f'<text x="{lx + 12}" y="{ly + i * 22 + 4}" font-size="12">{words}</text>')
    out.append("</svg>")
    return "\n".join(out)


def _step(raw: float) -> float:
    """The round step (1, 2, 2.5 or 5 times a power of ten) nearest above `raw`, for an axis's ticks."""
    if raw <= 0:
        return 1.0
    power = 10 ** math.floor(math.log10(raw))
    return next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw - 1e-12)


def _ticks(lo: float, hi: float, step: float) -> list[float]:
    """Every multiple of `step` from lo to hi, both ends included when they fall on one."""
    first = math.ceil(lo / step - 1e-9)
    return [round(i * step, 10) for i in range(first, math.floor(hi / step + 1e-9) + 1)]


def _rules(c: dict) -> str:
    """The chart's colours as plain CSS rules, no custom properties, so any SVG renderer reads them."""
    return (f".surface{{fill:{c['surface']}}} text{{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;"
            f"fill:{c['text']}}} .muted{{fill:{c['muted']}}} .grid{{stroke:{c['grid']};stroke-width:1}} "
            f".frontier{{fill:{c['frontier']};stroke:{c['surface']};stroke-width:2}} "
            f".dominated{{fill:{c['dominated']};stroke:{c['surface']};stroke-width:2}} "
            f".line{{fill:none;stroke:{c['frontier']};stroke-width:2}} .need{{stroke:{c['muted']};stroke-width:1}}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("folders", nargs="+", help="each arm's results folder: one configuration each")
    p.add_argument("--k", type=int, default=1, help="pass^k over tasks (default 1: the pass rate)")
    p.add_argument("--need", type=float, help="the accuracy the task needs, from eval/thresholds/")
    p.add_argument("--label", action="append", default=[], help="a configuration's name, one per folder, in order")
    p.add_argument("--out", help="write the SVG here")
    p.add_argument("--json", help="write the numbers here")
    p.add_argument("--title", default="Accuracy against cost, every configuration")
    p.add_argument("--cost", choices=sorted(COSTS), default="mean",
                   help="which cost of a run the frontier and the choice compare (default: mean)")
    args = p.parse_args(argv)
    labels = args.label + [None] * (len(args.folders) - len(args.label))
    configs = [configuration(Path(f), args.k, label) for f, label in zip(args.folders, labels)]
    same_tasks(configs)
    configs = mark_frontier(configs, args.cost)
    chosen = choose(configs, args.need, args.cost)
    print(table(configs, chosen, args.need, args.cost))
    if args.out:
        Path(args.out).write_text(svg(configs, chosen, args.need, args.title, args.cost), encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps({"need": args.need, "k": args.k, "cost": args.cost, "configurations": configs,
                                               "choice": chosen["name"] if chosen else None}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
