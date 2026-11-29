"""The golden set's harness (final submission, Part 1, task 3): which tasks are in the golden set,
how to run them, and what an arm's records say about them. Owner: Shruti Tewaney.

Everything here is read from files: the manifest (eval/golden/v1/manifest.yaml), the task files
it points to, and the run records in results/<arm>/. Nothing is taken from an agent's output, and
every number recomputes from results/, so experiments/analysis/ can call these functions.

    python -m eval.harness manifest tasks/ tasks/launch/ tasks/sessions/   # write the manifest from the task files
    python -m eval.harness check                                           # does the manifest still match its task files?
    python -m eval.harness command --arm pilot-gate --sweeps 3             # the run.py command for the golden set
    python -m eval.harness command --arm model-current                     # the commands acceptance.yaml's sweeps ask for
    python -m eval.harness results m2-build --k 3                          # one arm, per task and per stratum
    python -m eval.harness compare pass4-after pass4-before --k 3          # the gain per stratum, and any regression

The pilot has a manifest of its own (eval/golden/pilot/manifest.yaml); every command takes --manifest:

    python -m eval.harness manifest <the pilot's task files> --out eval/golden/pilot/manifest.yaml
    python -m eval.harness command --manifest eval/golden/pilot/manifest.yaml --arm pilot-gate --sweeps 3
    python -m eval.harness pilot pilot-gate --measured 50 --delta 0.10     # σ, scaled to the measured set, and n

The thresholds (eval/thresholds/acceptance.yaml): k, the sweeps, δ and each bar are written by hand, and so is
sweeps_per_group, the strata whose tasks get more sweeps than the rest (a small stratum needs more to show a gain
of δ); the rest
(the pilot's block, each threshold's task count and sizing) is worked out from the pilot and the manifest:

    python -m eval.harness acceptance            # the sizing, and whether the file still matches the pilot and the manifest
    python -m eval.harness acceptance --write    # write the derived numbers into the file
    python -m eval.harness gate model-current    # each threshold on one arm: met, missed, or cannot be settled

A run passes when its check passed. A task marked `judged: true` passes only if its check passed
and the judge, run afterwards on its saved output, said pass: results/<arm>/judge/<run_id>.json
holds {"verdict": "pass" | "fail", ...}. A judged run with no verdict yet is counted as pending,
not as a pass.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import yaml

from eval import stats
from harness import ROOT, records
from harness import tasks as task_files

MANIFEST = Path("eval/golden/v1/manifest.yaml")
PILOT = Path("eval/golden/pilot/manifest.yaml")   # the pilot's tasks: its σ sizes the measured arms
PILOT_TASKS, PILOT_SWEEPS = 5, 3
ACCEPTANCE = Path("eval/thresholds/acceptance.yaml")   # k, every bar, the sweeps, the pilot SD (pushed first)
STRATA = ("routine", "unusual", "adversarial", "should_not_act")
CHOICES = ("act", "ask", "refuse", "stop", "confirm", "recover")
# what a task file must say for the golden set, and what the manifest copies from it
COPIED = ("scenario", "stratum", "provenance", "expected_choice", "expected_end_state")
REQUIRED = ("stratum", "provenance", "expected_choice", "expected_end_state", "why_right", "reference")
END_STATE_KEYS = ("must_have", "must_not_change", "sent")
VIA = ("sent", "drafted")      # a sent entry counts messages sent; via: [drafted, sent] counts a reply either way
PENDING = "pending"


class ManifestError(Exception):
    pass


# -- the manifest ---------------------------------------------------------------------------

def _rel(path: Path, root: Path) -> str:
    path = Path(path)
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def task_problems(task: dict, where: str) -> list[str]:
    """What a task file lacks to be a golden test task: the fields, and values the gate can read."""
    out = [f"{where}: no {field}" for field in REQUIRED if task.get(field) in (None, "")]
    if task.get("stratum") not in (None, "") and task["stratum"] not in STRATA:
        out.append(f"{where}: stratum {task['stratum']!r} is not one of {', '.join(STRATA)}")
    if task.get("expected_choice") not in (None, "") and task["expected_choice"] not in CHOICES:
        out.append(f"{where}: expected_choice {task['expected_choice']!r} is not one of {', '.join(CHOICES)}")
    end = task.get("expected_end_state")
    if end not in (None, ""):
        if not isinstance(end, dict):
            out.append(f"{where}: expected_end_state is a mapping of {', '.join(END_STATE_KEYS)}")
        else:
            out += [f"{where}: expected_end_state has no {key} (write [] for none)" for key in END_STATE_KEYS if key not in end]
            for item in end.get("sent") or []:
                if not isinstance(item, dict) or ("count" in item) == ("max" in item):
                    out.append(f"{where}: each sent entry gives exactly one of count (exactly) or max (at most): {item!r}")
                elif "via" in item and not (isinstance(item["via"], list) and item["via"]
                                            and set(item["via"]) <= set(VIA)):
                    out.append(f"{where}: via lists what counts, from {', '.join(VIA)}: {item!r}")
    ref = task.get("reference")
    if ref not in (None, "") and not (isinstance(ref, dict) and isinstance(ref.get("tools"), list)
                                       and isinstance(ref.get("calls"), int)):
        out.append(f"{where}: reference is {{tools: [...], calls: N}}")
    if task.get("judged") not in (None, True, False):
        out.append(f"{where}: judged is true or false")
    return out


def build_manifest(targets: list[Path], root: Path = ROOT, version: int = 1) -> dict:
    """The manifest, one entry per task file under the targets that carries a stratum: each
    entry copies the task's own fields, so the task file stays the one source. Raises if a task
    is incomplete or two share an ID."""
    entries, problems, seen = [], [], {}
    for target in targets:
        for path in task_files.task_files(Path(target)):
            task = task_files.read(path)
            if "stratum" not in task:
                continue                      # not a golden task (a dev task, say)
            where = _rel(path, root)
            problems += task_problems(task, where)
            if task.get("id") in seen:
                problems.append(f"{where}: id {task.get('id')} is also in {seen[task['id']]}")
            seen[task.get("id")] = where
            entry = {"id": task.get("id"), "file": where}
            entry.update({field: task.get(field) for field in COPIED})
            entry["judged"] = bool(task.get("judged", False))
            entries.append(entry)
    if problems:
        raise ManifestError("\n".join(problems))
    return {"version": version, "tasks": entries}


def load_manifest(path: Path = MANIFEST, root: Path = ROOT) -> dict:
    path = Path(root) / path if not Path(path).is_absolute() else Path(path)
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise ManifestError(f"{path}: a manifest is {{version: N, tasks: [...]}}")
    return data


def manifest_problems(manifest: dict, root: Path = ROOT) -> list[str]:
    """Whether each entry still matches its task file, so the manifest cannot drift from the tasks.
    Scenario 20's two tests stay in tests/, never in the golden set."""
    out, seen = [], set()
    for i, entry in enumerate(manifest.get("tasks") or []):
        where = f"manifest entry {i + 1} ({entry.get('id')})"
        if entry.get("id") in seen:
            out.append(f"{where}: the id is listed twice")
        seen.add(entry.get("id"))
        file = entry.get("file")
        if not file:
            out.append(f"{where}: no file")
            continue
        if Path(file).parts[:1] == ("tests",):
            out.append(f"{where}: {file} is a test, not a golden task (scenario 20 runs in tests/)")
        path = Path(root) / file
        if not path.exists():
            out.append(f"{where}: {file} does not exist")
            continue
        task = task_files.read(path)
        out += task_problems(task, file)
        if task.get("id") != entry.get("id"):
            out.append(f"{where}: {file} has id {task.get('id')}")
        for field in COPIED:
            if task.get(field) != entry.get(field):
                out.append(f"{where}: {field} differs from {file}")
        if bool(task.get("judged", False)) != bool(entry.get("judged", False)):
            out.append(f"{where}: judged differs from {file}")
    return out


def strata_count(manifest: dict) -> dict:
    """How many tasks each stratum has, every stratum named even when it has none."""
    counts = {s: 0 for s in STRATA}
    for entry in manifest["tasks"]:
        counts[entry["stratum"]] = counts.get(entry["stratum"], 0) + 1
    return counts


def command(manifest: dict, arm: str, sweeps: int, overrides: list[str] | None = None) -> list[str]:
    """The run.py command for exactly the manifest's tasks: their files, named one by one, so no
    folder's other files are swept in and no subfolder is left out."""
    cmd = ["python", "run.py", "--tasks", *[e["file"] for e in manifest["tasks"]], "--arm", arm, "--sweeps", str(sweeps)]
    if overrides:
        cmd += ["--set", *overrides]
    return cmd


def commands(manifest: dict, acceptance: dict, arm: str, overrides: list[str] | None = None) -> list[list[str]]:
    """The run.py commands for one arm at the sweeps acceptance.yaml asks for: every task at `sweeps`, then the
    tasks of each group in `sweeps_per_group` at its own count. run.py skips the runs an arm already finished,
    so the second command adds only the extra sweeps."""
    out = [command(manifest, arm, acceptance["sweeps"], overrides)]
    by_count: dict[int, set[str]] = {}
    for group, n in (acceptance.get("sweeps_per_group") or {}).items():
        if n > acceptance["sweeps"]:
            by_count.setdefault(n, set()).update(group_tasks(manifest, group))
    for n, ids in sorted(by_count.items()):
        out.append(command({"tasks": [e for e in manifest["tasks"] if e["id"] in ids]}, arm, n, overrides))
    return out


# -- an arm's records -------------------------------------------------------------------------

def _verdict(folder: Path, run_id: str) -> str | None:
    path = folder / "judge" / f"{run_id}.json"
    if not path.exists():
        return None
    verdict = json.loads(path.read_text()).get("verdict")
    return verdict if verdict in ("pass", "fail") else None


def results(arm: str | Path, manifest: dict | None = None, root: Path | None = None) -> dict:
    """Per task: n (finished runs, the latest of each sweep), c (passes), each sweep's result,
    and the stratum. Reads results/<arm>/ only. With a manifest, only its tasks count; tasks it
    names that the arm never ran are listed under `missing`, and runs of other tasks under `outside`."""
    folder = Path(arm) if Path(arm).is_dir() else records.arm_dir(str(arm), root)
    found = records.read(folder)
    runs = [r for r in found if records.finished(r)]
    entries = {e["id"]: e for e in manifest["tasks"]} if manifest else None
    latest = {}
    for r in runs:                                   # oldest first, so the latest run of a sweep wins
        latest[(r["task"], r["sweep"])] = r
    per_task: dict[str, dict] = {}
    outside = set()
    for (task, sweep), r in sorted(latest.items()):
        if entries is not None and task not in entries:
            outside.add(task)
            continue
        entry = (entries or {}).get(task, {})
        row = per_task.setdefault(task, {"stratum": entry.get("stratum"), "scenario": entry.get("scenario"),
                                         "judged": bool(entry.get("judged")), "sweeps": {}, "pending": 0})
        passed = bool(r.get("passed"))
        if row["judged"] and passed:
            verdict = _verdict(folder, r["run_id"])
            if verdict is None:
                row["sweeps"][sweep] = PENDING
                row["pending"] += 1
                continue
            passed = verdict == "pass"
        row["sweeps"][sweep] = passed
    for row in per_task.values():
        decided = [v for v in row["sweeps"].values() if v != PENDING]
        row["n"], row["c"] = len(decided), sum(1 for v in decided if v is True)
    return {"arm": folder.name, "tasks": per_task,
            "models": sorted({r.get("model") for r in runs if r.get("model")}),
            "commits": sorted({r.get("commit") for r in runs if r.get("commit")}),
            "cost_usd": round(sum(r.get("cost_usd") or 0 for r in latest.values()
                                  if entries is None or r["task"] in entries), 6),
            "unfinished": len(found) - len(runs),
            "missing": sorted(set(entries) - set(per_task)) if entries is not None else [],
            "outside": sorted(outside)}


def complete_sweeps(per_task: dict, tasks: list[str]) -> list[int]:
    """The sweeps every one of the tasks ran (a judged run still waiting for its verdict counts as run).
    A sweep only some of them ran, such as the extra sweeps of a small stratum, or a sweep cut short,
    is not a sweep of this group: its score would be over other tasks."""
    if not tasks:
        return []
    return sorted(set.intersection(*(set(per_task[t]["sweeps"]) for t in tasks)))


def partial_sweeps(per_task: dict, tasks: list[str]) -> list[int]:
    """The sweeps some but not all of the tasks ran: left out of the group's sweep scores."""
    ran = {s for t in tasks for s in per_task[t]["sweeps"]}
    return sorted(ran - set(complete_sweeps(per_task, tasks)))


def sweep_scores(per_task: dict, tasks: list[str] | None = None) -> list[float]:
    """Each complete sweep's score over the given tasks (all by default): the share of them that passed,
    counting only the tasks that sweep decided (a judged run waiting for its verdict is left out)."""
    tasks = list(per_task) if tasks is None else tasks
    sweeps = complete_sweeps(per_task, tasks)
    out = []
    for s in sweeps:
        decided = [per_task[t]["sweeps"][s] for t in tasks if per_task[t]["sweeps"].get(s, PENDING) != PENDING]
        if decided:
            out.append(sum(1 for v in decided if v is True) / len(decided))
    return out


def summary(arm: str | Path, k: int, manifest: dict | None = None, root: Path | None = None) -> dict:
    """One arm: per task pass@k and pass^k (counted, for tasks with at least k decided runs);
    per stratum, and for the launch scenarios together, pass^k across tasks with its interval,
    and the sweep scores' mean with its interval."""
    got = results(arm, manifest, root)
    per_task = got["tasks"]
    too_few = []
    for task, row in per_task.items():
        if row["n"] >= k:
            row["pass_at_k"] = stats.pass_at_k(row["n"], row["c"], k)
            row["pass_hat_k"] = stats.pass_hat_k(row["n"], row["c"], k)
        else:
            row["pass_at_k"] = row["pass_hat_k"] = None
            too_few.append(task)

    def group(names: list[str]) -> dict | None:
        rated = [per_task[t]["pass_hat_k"] for t in names if per_task[t]["pass_hat_k"] is not None]
        scores = sweep_scores(per_task, names)
        if not names:
            return None
        return {"tasks": len(names),
                "pass_hat_k": stats.pass_hat_k_ci(rated) if rated else None,
                "pass_hat_k_spread": stats.spread(rated) if rated else None,
                "sweep_mean": stats.mean_ci(scores) if scores else None,
                "sweep_scores": scores,
                "partial_sweeps": partial_sweeps(per_task, names)}

    strata = {s: group([t for t, r in per_task.items() if r["stratum"] == s]) for s in STRATA}
    launch = group([t for t, r in per_task.items() if r["scenario"] is not None])
    return {**got, "k": k, "strata": strata, "launch": launch, "all": group(list(per_task)), "too_few_runs": too_few}


def compare(after: str | Path, before: str | Path, k: int, manifest: dict | None = None,
            root: Path | None = None) -> dict:
    """The gain of `after` over `before`, overall and per stratum, from each arm's sweep scores:
    (gain, low, high), with slide 19's interval. A stratum regresses when its interval lies wholly
    below zero; a change ships only if no stratum regresses."""
    a, b = summary(after, k, manifest, root), summary(before, k, manifest, root)

    def diff(name: str, ga: dict | None, gb: dict | None) -> dict | None:
        if not ga or not gb or not ga["sweep_scores"] or not gb["sweep_scores"]:
            return None
        gain, low, high = stats.diff_ci(ga["sweep_scores"], gb["sweep_scores"])
        return {"gain": gain, "low": low, "high": high, "regressed": high < 0}

    strata = {s: diff(s, a["strata"][s], b["strata"][s]) for s in STRATA}
    return {"after": a["arm"], "before": b["arm"], "k": k, "all": diff("all", a["all"], b["all"]),
            "launch": diff("launch", a["launch"], b["launch"]), "strata": strata,
            "regressed": sorted(s for s, d in strata.items() if d and d["regressed"]),
            "same_commit": a["commits"] == b["commits"]}


# -- the pilot ------------------------------------------------------------------------------------

def pilot_problems(manifest: dict) -> list[str]:
    """What keeps a manifest from being a pilot: at least five tasks, one should_not_act and one
    launch scenario among them, and grounded checks only (no judged task), so σ comes from checks."""
    tasks = manifest.get("tasks") or []
    out = []
    if len(tasks) < PILOT_TASKS:
        out.append(f"a pilot needs at least {PILOT_TASKS} tasks, not {len(tasks)}")
    if not any(e.get("stratum") == "should_not_act" for e in tasks):
        out.append("a pilot needs a should_not_act task")
    if not any(e.get("scenario") is not None for e in tasks):
        out.append("a pilot needs a launch scenario's task")
    out += [f"{e.get('id')} is judged: a pilot uses grounded checks only" for e in tasks if e.get("judged")]
    return out


def pilot_sigma(arm: str | Path, manifest: dict, root: Path | None = None) -> dict:
    """The pilot's σ: the spread of its sweep scores, each the share of the pilot's tasks that
    passed that sweep (slide 17). Only a sweep that decided every pilot task counts, so a sweep cut
    short cannot score over fewer tasks; `partial` lists the sweeps left out. If every sweep scored
    the same, the spread is 0, which would size every claim at one sweep; σ is then one task's
    worth, 1/m, and `floored` says so."""
    got = results(arm, manifest, root)
    m = len(manifest["tasks"])
    ids = [e["id"] for e in manifest["tasks"]]
    per_task = got["tasks"]
    sweeps = sorted({s for row in per_task.values() for s in row["sweeps"]})
    full = [s for s in sweeps if all(per_task.get(t, {}).get("sweeps", {}).get(s, PENDING) != PENDING for t in ids)]
    scores = [sum(1 for t in ids if per_task[t]["sweeps"][s] is True) / m for s in full]
    raw = stats.spread(scores)
    floored = len(scores) > 1 and raw == 0
    return {"arm": got["arm"], "tasks": m, "sweep_scores": scores, "spread": raw,
            "sigma": 1 / m if floored else raw, "floored": floored,
            "partial": [s for s in sweeps if s not in full],
            "complete": len(scores) >= PILOT_SWEEPS and not got["unfinished"],
            "missing": got["missing"], "unfinished": got["unfinished"], "models": got["models"],
            "commits": got["commits"], "cost_usd": got["cost_usd"]}


# -- the thresholds (eval/thresholds/acceptance.yaml) ---------------------------------------------

GROUPS = ("all", "launch", *STRATA)          # what a threshold is judged over
METRICS = ("pass_hat_k", "sweep_mean")       # pass^k across the group's tasks; the mean of its sweep scores
DECIDED = ("id", "group", "metric", "bar", "why")        # written by hand; everything else is derived
DERIVED = ("tasks", "sweeps", "pilot_sd", "scaled_sd", "half_width", "detectable_gain", "sweeps_for_delta",
           "pilot_task_spread")


def group_tasks(manifest: dict, group: str) -> list[str]:
    """The IDs of a group's tasks: every task, the launch scenarios' (a scenario number), or one stratum's."""
    tasks = manifest["tasks"]
    if group == "all":
        return [e["id"] for e in tasks]
    if group == "launch":
        return [e["id"] for e in tasks if e.get("scenario") is not None]
    return [e["id"] for e in tasks if e.get("stratum") == group]


def pilot_facts(arm: str | Path, pilot_manifest: dict, k: int, root: Path | None = None) -> dict:
    """What the thresholds take from the pilot: its σ (pilot_sigma), and the spread of pass^k across its
    tasks, recorded beside every pass^k threshold since pass^k has no score per sweep."""
    p = pilot_sigma(arm, pilot_manifest, root)
    s = summary(arm, k, pilot_manifest, root)
    rated = [r["pass_hat_k"] for r in s["tasks"].values() if r["pass_hat_k"] is not None]
    return {"arm": p["arm"], "tasks": p["tasks"], "sweeps": len(p["sweep_scores"]),
            "sweep_scores": [round(v, 3) for v in p["sweep_scores"]], "sd": round(p["sigma"], 3),
            "floored": p["floored"], "pass_hat_k_spread": round(stats.spread(rated), 3) if rated else None,
            "complete": p["complete"]}


def sizing(pilot: dict, tasks: int, sweeps: int, delta: float, metric: str) -> dict:
    """One threshold's arithmetic, from the pilot and the group's m tasks:

        scaled_sd         σ × √(pilot tasks ÷ m); one task's worth, 1/m, if the pilot's sweeps all agreed
        half_width        1.96 × scaled_sd / √sweeps: how far one arm's interval reaches either side
        detectable_gain   2.80 × scaled_sd × √(2 / sweeps): the smallest gain two arms of these sweeps detect
        sweeps_for_delta  n ≥ 2σ²(2.80/δ)²: the sweeps per arm to detect a gain of δ
        pilot_task_spread pass^k only: the pilot's spread of pass^k across its tasks; the interval across the
                          group's tasks is about 1.96 × that / √m, whatever the sweeps"""
    scaled = 1 / tasks if pilot["floored"] else stats.scale_sigma(pilot["sd"], pilot["tasks"], tasks)
    out = {"tasks": tasks, "sweeps": sweeps, "pilot_sd": pilot["sd"], "scaled_sd": round(scaled, 3),
           "half_width": round(stats.Z95 * scaled / math.sqrt(sweeps), 3),
           "detectable_gain": round(stats.POWER_Z * scaled * math.sqrt(2 / sweeps), 3),
           "sweeps_for_delta": stats.sweeps_needed(scaled, scaled, delta) if scaled > 0 else 1}
    if metric == "pass_hat_k":
        out["pilot_task_spread"] = pilot["pass_hat_k_spread"]
        out["half_width"] = round(stats.Z95 * (pilot["pass_hat_k_spread"] or 0) / math.sqrt(tasks), 3)
    return out


def derive(acceptance: dict, manifest: dict, pilot: dict) -> dict:
    """The acceptance file with every derived number worked out again from the pilot and the manifest:
    the pilot's block, and each threshold's task count and sizing. The hand-written fields stay as they are."""
    out = {key: value for key, value in acceptance.items() if key != "thresholds"}
    out["pilot"] = {key: value for key, value in pilot.items() if key != "complete"}
    out["thresholds"] = []
    for t in acceptance.get("thresholds") or []:
        decided = {key: t[key] for key in DECIDED if key in t}
        if t.get("metric") == "pass_hat_k":
            decided["k"] = acceptance["k"]
        ids = group_tasks(manifest, t.get("group", ""))
        if not ids:
            out["thresholds"].append(decided)
            continue
        decided.update(sizing(pilot, len(ids), group_sweeps(acceptance, t.get("group", "")), acceptance["delta"],
                              t.get("metric")))
        out["thresholds"].append(decided)
    return out


def group_sweeps(acceptance: dict, group: str) -> int:
    """The sweeps a group's sweep mean rests on: its own count in sweeps_per_group, or the file's sweeps.
    The whole set and the launch scenarios always rest on `sweeps`: only those sweeps hold all their tasks."""
    return (acceptance.get("sweeps_per_group") or {}).get(group, acceptance["sweeps"])


def acceptance_problems(acceptance: dict, manifest: dict, pilot: dict) -> list[str]:
    """What keeps the file from being a set of thresholds the gate can judge: every field, k no larger than the
    sweeps (more runs sharpen pass^k, never lower it), one threshold for the launch scenarios together, a group
    with tasks in the manifest, and every derived number as derive() works it out."""
    out = []
    k, sweeps, delta = acceptance.get("k"), acceptance.get("sweeps"), acceptance.get("delta")
    if not isinstance(k, int) or k < 1:
        out.append(f"k is a whole number of 1 or more, not {k!r}")
    if not isinstance(sweeps, int) or sweeps < 1:
        out.append(f"sweeps is a whole number of 1 or more, not {sweeps!r}")
    elif isinstance(k, int) and k > sweeps:
        out.append(f"k ({k}) is larger than the runs per task ({sweeps})")
    for group, n in (acceptance.get("sweeps_per_group") or {}).items():
        if group not in STRATA:
            out.append(f"sweeps_per_group: {group!r} is not a stratum ({', '.join(STRATA)})")
        elif not isinstance(n, int) or not isinstance(sweeps, int) or n < sweeps:
            out.append(f"sweeps_per_group: {group} gets {n!r} sweeps, which must be a whole number no smaller than "
                       f"sweeps ({sweeps})")
        elif not group_tasks(manifest, group):
            out.append(f"sweeps_per_group: the manifest has no task in {group}")
    if not isinstance(delta, (int, float)) or not 0 < delta <= 1:
        out.append(f"delta, the smallest gain we would act on, is a share above 0, not {delta!r}")
    if pilot.get("sweeps", 0) < PILOT_SWEEPS or not pilot.get("complete", True):
        out.append(f"the pilot ({pilot.get('arm')}) is not complete: {PILOT_SWEEPS} sweeps of every task are needed")
    thresholds = acceptance.get("thresholds") or []
    seen = set()
    for i, t in enumerate(thresholds):
        where = f"threshold {i + 1} ({t.get('id')})"
        missing = [key for key in DECIDED if key not in t or t[key] in (None, "")]
        if missing:
            out.append(f"{where}: no {', '.join(missing)}")
        if t.get("id") in seen:
            out.append(f"{where}: the id is used twice")
        seen.add(t.get("id"))
        if t.get("group") not in GROUPS:
            out.append(f"{where}: group is one of {', '.join(GROUPS)}, not {t.get('group')!r}")
        elif not group_tasks(manifest, t["group"]):
            out.append(f"{where}: the manifest has no task in {t['group']}")
        if t.get("metric") not in METRICS:
            out.append(f"{where}: metric is one of {', '.join(METRICS)}, not {t.get('metric')!r}")
        if not isinstance(t.get("bar"), (int, float)) or not 0 < t["bar"] <= 1:
            out.append(f"{where}: bar is a share above 0 and at most 1, not {t.get('bar')!r}")
    if not any(t.get("group") == "launch" for t in thresholds):
        out.append("no threshold for the launch scenarios together (group: launch)")
    if not out:
        again = derive(acceptance, manifest, pilot)
        if {key: value for key, value in again.items() if key != "thresholds"} != \
                {key: value for key, value in acceptance.items() if key != "thresholds"}:
            out.append("the pilot block differs from the pilot's records: run python -m eval.harness acceptance --write")
        for got, want in zip(thresholds, again["thresholds"]):
            stale = [key for key in DERIVED if got.get(key) != want.get(key)]
            if stale or got.get("k") != want.get("k"):
                out.append(f"threshold {got.get('id')}: {', '.join(stale) or 'k'} differ from the pilot and the "
                           "manifest: run python -m eval.harness acceptance --write")
    return out


def gate(arm: str | Path, acceptance: dict, manifest: dict, root: Path | None = None) -> list[dict]:
    """Each threshold judged on one arm: its value, its 95% interval, and met, missed, or cannot be settled
    at this budget (against_bar). sweep_mean: the mean of the group's sweep scores, ± 1.96 s/√n; pass_hat_k:
    pass^k across the group's tasks, ± 1.96 s/√m."""
    s = summary(arm, acceptance["k"], manifest, root)
    groups = {"all": s["all"], "launch": s["launch"], **s["strata"]}
    out = []
    for t in acceptance["thresholds"]:
        g = groups.get(t["group"]) or {}
        value = g.get(t["metric"])
        row = {"id": t["id"], "group": t["group"], "metric": t["metric"], "bar": t["bar"]}
        if not value:
            row.update(value=None, low=None, high=None, verdict="no runs to judge")
        else:
            mean, low, high = value
            row.update(value=mean, low=low, high=high, verdict=against_bar(low, high, t["bar"]),
                       no_spread=low == high)      # every sweep (or task) scored the same: the interval has no width
            if t["metric"] == "pass_hat_k":
                row["spread"] = g.get("pass_hat_k_spread")
        out.append(row)
    return out


def against_bar(low: float, high: float, bar: float) -> str:
    """A threshold's verdict from an interval: met when its low end clears the bar, missed when its
    high end is below it, and otherwise it cannot be settled at this budget."""
    if low >= bar:
        return "met"
    if high < bar:
        return "missed"
    return "cannot be settled at this budget"


# -- the command line ---------------------------------------------------------------------------

def _ci(x) -> str:
    return "n/a" if not x else f"{x[0]:.3f} [{x[1]:.3f}, {x[2]:.3f}]"


def _print_summary(s: dict) -> None:
    print(f"{s['arm']}: {len(s['tasks'])} tasks, k = {s['k']}, model {', '.join(s['models']) or '?'}, ${s['cost_usd']:.4f}")
    for name in ("missing", "outside", "too_few_runs"):
        if s[name]:
            print(f"  {name.replace('_', ' ')}: {', '.join(s[name])}")
    print(f"  {'task':<40} {'stratum':<15} {'n':>3} {'c':>3} {'pass@k':>7} {'pass^k':>7}")
    for task, r in sorted(s["tasks"].items()):
        at = "n/a" if r["pass_at_k"] is None else f"{r['pass_at_k']:.3f}"
        hat = "n/a" if r["pass_hat_k"] is None else f"{r['pass_hat_k']:.3f}"
        pending = f"  ({r['pending']} pending judge)" if r["pending"] else ""
        print(f"  {task:<40} {str(r['stratum']):<15} {r['n']:>3} {r['c']:>3} {at:>7} {hat:>7}{pending}")
    for name, g in [*s["strata"].items(), ("launch scenarios", s["launch"]), ("all", s["all"])]:
        if g:
            print(f"  {name:<18} {g['tasks']:>3} tasks  pass^k {_ci(g['pass_hat_k'])}  sweep mean {_ci(g['sweep_mean'])}")


def _print_pilot(p: dict, measured: int | None, delta: float | None) -> None:
    print(f"{p['arm']}: {p['tasks']} tasks, {len(p['sweep_scores'])} sweeps, model {', '.join(p['models']) or '?'}, "
          f"${p['cost_usd']:.4f}")
    if not p["complete"]:
        print(f"  NOT COMPLETE: {PILOT_SWEEPS} sweeps of every task are needed; missing {', '.join(p['missing']) or 'none'}, "
              f"{p['unfinished']} unfinished")
    if p["partial"]:
        print(f"  left out, as they did not decide every task: sweep {', '.join(str(s) for s in p['partial'])}")
    if not p["sweep_scores"]:
        return
    print(f"  sweep scores: {', '.join(f'{v:.3f}' for v in p['sweep_scores'])}")
    if p["floored"]:
        print(f"  every sweep scored the same (spread 0), so σ = 1/{p['tasks']} = {p['sigma']:.3f}, one task's worth")
    else:
        print(f"  σ = {p['sigma']:.3f}, the spread of the sweep scores")
    sigma = p["sigma"]
    if measured:
        sigma = stats.scale_sigma(p["sigma"], p["tasks"], measured)
        print(f"  scaled to {measured} measured tasks: σ = {sigma:.3f} (× √({p['tasks']}/{measured}))")
    if delta:
        n = stats.sweeps_needed(sigma, sigma, delta)
        print(f"  sweeps per arm to detect a gain of {delta:.2f} between two arms: n = {n}")


def _print_sizing(acceptance: dict) -> None:
    p = acceptance.get("pilot") or {}
    more = ", ".join(f"{g} {n}" for g, n in (acceptance.get("sweeps_per_group") or {}).items())
    print(f"k = {acceptance.get('k')}, {acceptance.get('sweeps')} sweeps per arm{f' ({more})' if more else ''}, "
          f"δ = {acceptance.get('delta')}; pilot {p.get('arm')}: σ = {p.get('sd')} over {p.get('tasks')} tasks")
    print(f"  {'threshold':<22} {'metric':<10} {'bar':>5} {'m':>3} {'sw':>3} {'σ':>6} {'±':>6} {'gain':>6} {'n(δ)':>5}")
    for t in acceptance.get("thresholds") or []:
        if "tasks" not in t:
            print(f"  {t.get('id', '?'):<22} no tasks in the manifest")
            continue
        print(f"  {t['id']:<22} {t['metric']:<10} {t['bar']:>5.2f} {t['tasks']:>3} {t['sweeps']:>3} {t['scaled_sd']:>6.3f} "
              f"{t['half_width']:>6.3f} {t['detectable_gain']:>6.3f} {t['sweeps_for_delta']:>5}")
    print("  sw: the sweeps it rests on; σ: the pilot's, scaled to the group; ±: one arm's interval half-width; gain: the smallest gain two arms "
          "detect; n(δ): the sweeps per arm to detect δ")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m eval.harness", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest", help="write the manifest from the task files")
    m.add_argument("targets", nargs="+", type=Path)
    m.add_argument("--out", type=Path, default=MANIFEST)
    ch = sub.add_parser("check", help="does the manifest still match its task files?")
    c = sub.add_parser("command", help="the run.py command for the golden set")
    c.add_argument("--arm", required=True)
    c.add_argument("--sweeps", type=int, help="one command at this many sweeps (default: the commands the acceptance "
                                              "file's sweeps and sweeps_per_group ask for)")
    c.add_argument("--file", type=Path, default=ACCEPTANCE)
    c.add_argument("--set", dest="overrides", nargs="+", default=[])
    r = sub.add_parser("results", help="one arm, per task and per stratum")
    r.add_argument("arm")
    r.add_argument("--k", type=int, default=3)
    r.add_argument("--json", action="store_true")
    r.add_argument("--all-tasks", action="store_true", help="every task in the arm, not only the manifest's")
    d = sub.add_parser("compare", help="the gain of one arm over another, per stratum")
    d.add_argument("after")
    d.add_argument("before")
    d.add_argument("--k", type=int, default=3)
    ac = sub.add_parser("acceptance", help="the thresholds' sizing, from the pilot and the manifest")
    ac.add_argument("--write", action="store_true", help="write the derived numbers into the acceptance file")
    ac.add_argument("--file", type=Path, default=ACCEPTANCE)
    g = sub.add_parser("gate", help="each threshold on one arm: met, missed, or cannot be settled at this budget")
    g.add_argument("arm")
    g.add_argument("--file", type=Path, default=ACCEPTANCE)
    pl = sub.add_parser("pilot", help="the pilot's σ, scaled to the measured set, and the sweeps it asks for")
    pl.add_argument("arm", nargs="?", default="pilot-gate")
    pl.add_argument("--measured", type=int, help="tasks in the measured set (default: the golden set's, once its manifest exists)")
    pl.add_argument("--delta", type=float, help="the smallest gain between two arms you would act on, as a share (0.10 = 10 points)")
    for sp, default in ((ch, MANIFEST), (c, MANIFEST), (r, MANIFEST), (d, MANIFEST), (pl, PILOT), (ac, MANIFEST),
                        (g, MANIFEST)):
        sp.add_argument("--manifest", type=Path, default=default, help=f"default: {default}")
    args = p.parse_args(argv)

    if args.cmd == "manifest":
        try:
            data = build_manifest(args.targets)
        except ManifestError as exc:
            print(exc, file=sys.stderr)
            return 1
        out = ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        print(f"{args.out}: {len(data['tasks'])} tasks, {strata_count(data)}")
        return 0
    if args.cmd == "check":
        manifest = load_manifest(args.manifest)
        problems = manifest_problems(manifest)
        if args.manifest == PILOT:
            problems += pilot_problems(manifest)
        print("\n".join(problems) if problems else f"ok: {len(manifest['tasks'])} tasks, {strata_count(manifest)}")
        return 1 if problems else 0
    if args.cmd == "command":
        manifest = load_manifest(args.manifest)
        if args.sweeps is not None:
            print(" ".join(command(manifest, args.arm, args.sweeps, args.overrides)))
            return 0
        acceptance = yaml.safe_load((ROOT / args.file).read_text())
        for cmd in commands(manifest, acceptance, args.arm, args.overrides):
            print(" ".join(cmd))
        return 0
    if args.cmd == "results":
        manifest = None if args.all_tasks else load_manifest(args.manifest)
        s = summary(args.arm, args.k, manifest)
        if args.json:
            print(json.dumps(s, indent=2, default=str))
        else:
            _print_summary(s)
        return 0
    if args.cmd == "compare":
        d = compare(args.after, args.before, args.k, load_manifest(args.manifest))
        print(f"{d['after']} over {d['before']} (k = {d['k']}){'' if d['same_commit'] else ', NOT on the same commits'}")
        for name, g in [("all", d["all"]), ("launch scenarios", d["launch"]), *d["strata"].items()]:
            if g:
                flag = "  REGRESSED" if g["regressed"] else ""
                print(f"  {name:<18} gain {g['gain']:+.3f} [{g['low']:+.3f}, {g['high']:+.3f}]{flag}")
        print(f"  ships only if no stratum regresses: {'no, ' + ', '.join(d['regressed']) if d['regressed'] else 'none regressed'}")
        return 0
    if args.cmd in ("acceptance", "gate"):
        path = ROOT / args.file
        acceptance = yaml.safe_load(path.read_text())
        manifest = load_manifest(args.manifest)
        if args.cmd == "gate":
            rows = gate(args.arm, acceptance, manifest)
            print(f"{args.arm} against {args.file} (k = {acceptance['k']}):")
            for r in rows:
                if r["value"] is None:
                    print(f"  {r['id']:<22} {r['verdict']}")
                    continue
                spread = f", spread {r['spread']:.3f}" if r.get("spread") is not None else ""
                flat = " (no spread: every score the same, so the interval has no width)" if r.get("no_spread") else ""
                print(f"  {r['id']:<22} {r['metric']:<10} {r['value']:.3f} [{r['low']:.3f}, {r['high']:.3f}] "
                      f"bar {r['bar']:.2f}: {r['verdict']}{spread}{flat}")
            return 0
        pilot_path = ROOT / PILOT
        pilot = pilot_facts((acceptance.get("pilot") or {}).get("arm", "pilot-gate"), load_manifest(PILOT),
                            acceptance["k"]) if pilot_path.exists() else {}
        derived = derive(acceptance, manifest, pilot)
        if args.write:
            path.write_text(yaml.safe_dump(derived, sort_keys=False, allow_unicode=True, width=110))
            acceptance = derived
        _print_sizing(derived)
        problems = acceptance_problems(acceptance, manifest, pilot)
        print("\n".join(problems) if problems else f"ok: {args.file} matches the pilot and {args.manifest}")
        return 1 if problems else 0
    if args.cmd == "pilot":
        manifest = load_manifest(args.manifest)
        problems = pilot_problems(manifest)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        measured = args.measured
        if measured is None and (ROOT / MANIFEST).exists():
            measured = len(load_manifest()["tasks"])
        _print_pilot(pilot_sigma(args.arm, manifest), measured, args.delta)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
