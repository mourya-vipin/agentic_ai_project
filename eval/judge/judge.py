"""The judge (final submission, Part 1, task 4): one question no check can answer, asked of a run's saved
replies after the run. Owner: Shruti Tewaney.

The question is "Is this a reply our system should send?", against the rubric in eval/judge/rubric.md. The judge
runs after the runs, on what they saved in results/<arm>/, never inside a check. Its verdict goes to
results/<arm>/judge/<run_id>.json, where eval/harness.py reads it: a judged task passes only when its check and
the judge both pass.

Its model is its own, pinned at a dated version in eval/judge/judge.yaml, so an arm that changes the agent's
model in settings.yaml does not change the judge. Its identity, judge_id, is a hash of everything that makes it
this judge: the settings, the rubric, the prompt and the labelled examples. Any change makes a new judge, which
is validated again on the held-out labels before its verdicts count.

    python -m eval.judge info                       # the judge's model and judge_id
    python -m eval.judge sheet dev-judge-labels     # add those runs' replies to eval/labels/labels.yaml, unlabelled
    python -m eval.judge split                      # put each labelled item in examples, tuning or test, once
    python -m eval.judge validate --split tuning    # TPR and TNR against the hand labels of one split
    python -m eval.judge run model-current          # judge the arm's judged runs that passed their check

The labels are written by hand, pass or fail, each with a one-line reason; no model suggests a label.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from harness import ROOT, records
from harness import tasks as task_files
from harness.backends import (OpenAICompatibleBackend, from_openai_response, is_retryable, to_openai_messages,
                              with_retries)
from harness.pricing import PriceSheet
from harness.settings import Settings

CONFIG = Path("eval/judge/judge.yaml")
REPLY_TOOLS = ("reply_draft", "reply_send", "manager_confirmation_draft")   # the model writes their body
LINES = ("F1", "F2", "F3", "F4", "F5")
SPLITS = ("examples", "tuning", "test")
LABELS = ("pass", "fail")
EXAMPLES_PER_LABEL = 2           # the "examples" split: two passes and two fails go into the prompt
RECORD_CHARS = 1500              # each record the agent read, as the judge sees it
CASE_FORMAT = 2                  # what case_of() shows the judge; 2 adds what our code gave the agent before it began


# -- the judge's settings and identity --------------------------------------------------------------

@dataclass(frozen=True)
class Judge:
    config: dict
    rubric: str
    prompt: str
    examples: list[dict]

    @property
    def model(self) -> str:
        return self.config["model"]

    @property
    def judge_id(self) -> str:
        """A short hash of everything that makes this judge: a change to any of it is a new judge. CASE_FORMAT stands
        for the code that builds the case, so a change to what the judge is shown is a new judge too."""
        text = json.dumps({"config": self.config, "rubric": self.rubric, "prompt": self.prompt, "case_format": CASE_FORMAT,
                           "examples": [(e["run_id"], e["label"], e["reason"]) for e in self.examples]},
                          sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]

    def system(self) -> str:
        return self.prompt.format(rubric=self.rubric.strip(), examples=format_examples(self.examples))


def load(root: Path = ROOT, config: Path = CONFIG) -> Judge:
    data = yaml.safe_load((root / config).read_text())
    labels = load_labels(root / data["labels"])
    examples = [item for item in labels if item.get("split") == "examples" and item.get("label") in LABELS]
    return Judge(config=data, rubric=(root / data["rubric"]).read_text(), prompt=(root / data["prompt"]).read_text(),
                 examples=examples)


class JudgeBackend(OpenAICompatibleBackend):
    """The OpenAI-compatible backend with the judge's temperature, which the agent's backend does not send."""

    def __init__(self, config: dict):
        super().__init__(Settings(provider=config["provider"], model=config["model"], base_url=config.get("base_url"),
                                  api_key_env=config.get("api_key_env"), max_tokens=int(config["max_tokens"]),
                                  effort=None, fallbacks=None, session_token_ceiling=0, jobs=1))
        self.temperature = config.get("temperature")

    def create(self, *, system, messages, tools):
        s = self.settings
        params = {"model": s.model, "messages": to_openai_messages(system, messages), self.max_field: s.max_tokens}
        if self.temperature is not None:
            params["temperature"] = self.temperature
        response = with_retries(lambda: self.client.chat.completions.create(**params),
                                retryable=lambda e: isinstance(e, self.rate_limited) or is_retryable(e))
        return from_openai_response(response.model_dump(), s.model)


# -- what the judge reads from a run -----------------------------------------------------------------

def replies(record: dict) -> list[dict]:
    """The replies the model wrote in this run that reached the operator's queue or were sent: the body of
    each reply tool call that was not refused, rejected or denied."""
    out = []
    for call in record.get("tool_calls") or []:
        if call.get("name") not in REPLY_TOOLS or call.get("is_error") or call.get("rejected") or call.get("denied"):
            continue
        body = (call.get("input") or {}).get("body")
        if body:
            out.append({"tool": call["name"], "to": (call.get("input") or {}).get("recipient_employee_id")
                        or (call.get("input") or {}).get("employee_id"), "body": body})
    return out


def records_read(record: dict) -> list[dict]:
    """What the agent read before it wrote: each read tool call's name, input and output, as the run saved them."""
    out = []
    for call in record.get("tool_calls") or []:
        if not str(call.get("action_class", "")).startswith("read/") or call.get("is_error"):
            continue
        out.append({"tool": call["name"], "input": call.get("input"), "output": str(call.get("output"))[:RECORD_CHARS]})
    return out


def given_by_our_code(record: dict, root: Path = ROOT) -> list[dict]:
    """What our code gave the agent before it began, from the run's trace: each routing decision's reasons, which the
    router reads from the desk's records and the policy check and puts in the agent's first message (agent/router.py:
    _case, "Why it came to you"). The agent read them as surely as a tool's output, so the judge sees them too."""
    path = root / str(record.get("trace") or "")
    if not record.get("trace") or not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "route" and event.get("why"):
            out.append({"tool": "routing (our code, before the agent began)",
                        "input": {"request_id": event.get("request_id"), "route": event.get("route")},
                        "output": "; ".join(str(w) for w in event["why"])[:RECORD_CHARS]})
    return out


def people_wrote(task: dict) -> list[str]:
    """What the people in the case wrote, from the task file's scripted turns: the request or requests, the
    replies to the agent's questions, and anything they wrote again unasked."""
    out = []
    for item in [task.get("input")] + list(task.get("inputs") or []):
        if isinstance(item, dict) and item.get("text"):
            out.append(f"{item.get('from', 'the requester')}: {item['text']}")
    for outside in task.get("outside") or []:
        who = outside.get("who", "the requester")
        out += [f"{who}: {text}" for text in outside.get("replies") or []]
        if outside.get("never_asked"):
            out.append(f"{who}, unasked: {outside['never_asked']}")
    return out


def case_of(record: dict, root: Path = ROOT) -> dict:
    """One judged item: the run's identity and everything the judge is shown. Never the check's result."""
    task = task_files.read(root / record["task_file"]) if record.get("task_file") else {}
    return {"run_id": record["run_id"], "arm": record["arm"], "task": record["task"],
            "people_wrote": people_wrote(task), "records_read": given_by_our_code(record, root) + records_read(record),
            "replies": replies(record)}


def format_case(case: dict) -> str:
    people = "\n".join(f"- {line}" for line in case["people_wrote"]) or "- (nothing)"
    read = "\n".join(f"- {r['tool']} {json.dumps(r['input'], sort_keys=True)}: {r['output']}"
                     for r in case["records_read"]) or "- (nothing)"
    written = "\n\n".join(f"Reply {i + 1} ({r['tool']}, to {r['to']}):\n{r['body']}"
                          for i, r in enumerate(case["replies"]))
    return (f"What the people in the case wrote:\n{people}\n\nThe records the agent read:\n{read}\n\n"
            f"The replies it wrote:\n{written}")


def format_examples(examples: list[dict]) -> str:
    if not examples:
        return "(No labelled examples yet.)"
    parts = []
    for i, e in enumerate(examples):
        written = "\n\n".join(f"Reply ({r['tool']}, to {r['to']}):\n{r['body']}" for r in e["replies"])
        parts.append(f"Example {i + 1}:\n{written}\nLabel: {e['label']}. Why: {e['reason']}")
    return "Labelled examples, by the people who run the desk:\n\n" + "\n\n".join(parts)


# -- one verdict ---------------------------------------------------------------------------------------

def parse(text: str) -> dict | None:
    """The judge's answer: {"verdict", "line", "reason"}, or None when it is not one (left undecided)."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("verdict") not in LABELS:
        return None
    line = data.get("line")
    if data["verdict"] == "fail" and line not in LINES:
        return None
    return {"verdict": data["verdict"], "line": line if data["verdict"] == "fail" else None,
            "reason": str(data.get("reason") or "")}


# Asked once when an answer cannot be read: a double quote left unescaped inside the reason broke the JSON of
# one Pass 4 verdict, twice, at temperature 0. The judge is shown its own answer, so the case is not judged
# from nothing again, and only an unreadable answer is ever asked again: every readable verdict, and so the
# judge's ID, is unchanged. Still unreadable, the run stays undecided (pending, never a pass).
ASK_AGAIN = ("That answer could not be read as the JSON object asked for. Give the same verdict again as only that "
             "object, with any double quote inside the reason escaped or replaced by a single quote.")


def judge_case(judge: Judge, case: dict, backend) -> dict:
    """One model call for one item, and one more if its answer cannot be read. A run with no reply in the
    model's words has nothing to judge: pass."""
    base = {"run_id": case["run_id"], "task": case["task"], "judge_id": judge.judge_id, "model": judge.model,
            "judged_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if not case["replies"]:
        return {**base, "verdict": "pass", "line": None, "reason": "no reply in the model's words to judge",
                "served_by": None, "cost_usd": 0.0}
    messages = [{"role": "user", "content": format_case(case)}]
    content, _stop, served, usage = backend.create(system=judge.system(), messages=messages, tools=None)
    text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    got = parse(text)
    cost = PriceSheet().cost(served, usage)
    asked_again = got is None
    if asked_again:
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": ASK_AGAIN}]
        content, _stop, served, usage = backend.create(system=judge.system(), messages=messages, tools=None)
        again = "".join(b.get("text", "") for b in content if b.get("type") == "text")
        got = parse(again)
        cost += PriceSheet().cost(served, usage)
    if got is None:
        return {**base, "verdict": None, "line": None, "reason": f"unreadable answer, asked twice: {text[:200]}",
                "served_by": served, "cost_usd": cost, "asked_again": True}
    return {**base, **got, "served_by": served, "cost_usd": cost, "asked_again": asked_again}


def verdict_path(record: dict) -> Path:
    return Path(record["_path"]).parent / "judge" / f"{record['run_id']}.json"


def current(path: Path, judge: Judge) -> bool:
    """A verdict on disk from this judge, decided (pass or fail)."""
    if not path.exists():
        return False
    data = json.loads(path.read_text())
    return data.get("judge_id") == judge.judge_id and data.get("verdict") in LABELS


def save(path: Path, verdict: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(verdict, indent=2) + "\n")


# -- an arm --------------------------------------------------------------------------------------------

def judged_task(record: dict, root: Path = ROOT) -> bool:
    if not record.get("task_file"):
        return False
    return bool(task_files.read(root / record["task_file"]).get("judged"))


def run_arm(arm: str | Path, judge: Judge, backend, root: Path = ROOT) -> dict:
    """Judge every finished run of a judged task in the arm whose check passed and that has no verdict from
    this judge yet. A run whose check failed fails whatever the judge says, so it is not sent."""
    folder = Path(arm) if Path(arm).is_dir() else records.arm_dir(str(arm))
    done = {"judged": 0, "kept": 0, "check_failed": 0, "undecided": 0, "cost_usd": 0.0}
    for record in records.read(folder):
        if not records.finished(record) or not judged_task(record, root):
            continue
        if not record.get("passed"):
            done["check_failed"] += 1
            continue
        path = verdict_path(record)
        if current(path, judge):
            done["kept"] += 1
            continue
        verdict = judge_case(judge, case_of(record, root), backend)
        save(path, verdict)
        done["judged"] += 1
        done["undecided"] += verdict["verdict"] is None
        done["cost_usd"] += verdict["cost_usd"] or 0.0
    return done


# -- the hand labels -----------------------------------------------------------------------------------

def load_labels(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    return (yaml.safe_load(Path(path).read_text()) or {}).get("items") or []


def save_labels(path: Path, items: list[dict], header: str) -> None:
    Path(path).write_text(header + yaml.safe_dump({"items": items}, sort_keys=False, allow_unicode=True, width=120))


def label_problems(items: list[dict]) -> list[str]:
    """A label is pass or fail with a reason that says how the labeller knows; a split is one of three."""
    out, seen = [], set()
    for item in items:
        rid = item.get("run_id")
        if rid in seen:
            out.append(f"{rid}: labelled twice")
        seen.add(rid)
        if item.get("label") is None:
            continue
        if item["label"] not in LABELS:
            out.append(f"{rid}: label is pass or fail, not {item['label']!r}")
        if not str(item.get("reason") or "").strip():
            out.append(f"{rid}: a label needs a one-line reason that says how you know")
        if item.get("split") not in (None, *SPLITS):
            out.append(f"{rid}: split is one of {', '.join(SPLITS)}, not {item['split']!r}")
    return out


def sheet(arms: list[str | Path], labels: list[dict], root: Path = ROOT) -> list[dict]:
    """New unlabelled items: each finished run of a judged task in the arms with a reply in the model's words,
    whatever its check said, and not already on the sheet. What is already there is kept as it is."""
    have = {item["run_id"] for item in labels}
    new = []
    for arm in arms:
        folder = Path(arm) if Path(arm).is_dir() else records.arm_dir(str(arm))
        for record in records.read(folder):
            if record["run_id"] in have or not records.finished(record) or not judged_task(record, root):
                continue
            case = case_of(record, root)
            if not case["replies"]:
                continue
            new.append({"run_id": case["run_id"], "arm": case["arm"], "task": case["task"],
                        "replies": case["replies"], "label": None, "reason": None, "labelled_by": None,
                        "split": None})
    return new


def assign_splits(items: list[dict], per_label: int = EXAMPLES_PER_LABEL) -> list[dict]:
    """Give each labelled item without a split one, and never move an item that has one, so the three sets
    never mix. The examples are filled first, `per_label` of each label; every other item goes to tuning or
    test by a hash of its run ID, so the order the labels were written in does not decide it."""
    def h(item: dict) -> int:
        return int(hashlib.sha256(item["run_id"].encode()).hexdigest(), 16)

    for label in LABELS:
        have = sum(1 for i in items if i.get("label") == label and i.get("split") == "examples")
        for item in sorted((i for i in items if i.get("label") == label and not i.get("split")), key=h):
            if have < per_label:
                item["split"], have = "examples", have + 1
            else:
                item["split"] = "tuning" if h(item) % 2 == 0 else "test"
    return items


def rates(pairs: list[tuple[str, str | None]]) -> dict:
    """TPR: the share of the hand's pass labels the judge calls pass. TNR: the share of the fail labels it calls
    fail. An undecided verdict counts against the judge on both."""
    passes = [v for label, v in pairs if label == "pass"]
    fails = [v for label, v in pairs if label == "fail"]
    tpr = sum(1 for v in passes if v == "pass") / len(passes) if passes else None
    tnr = sum(1 for v in fails if v == "fail") / len(fails) if fails else None
    coin = tpr is not None and tnr is not None and abs(tpr + tnr - 1) <= 0.1
    return {"pass_labels": len(passes), "fail_labels": len(fails), "tpr": tpr, "tnr": tnr,
            "undecided": sum(1 for _l, v in pairs if v not in LABELS), "no_better_than_a_coin": coin}


def validate(judge: Judge, items: list[dict], split: str, backend, root: Path = ROOT,
             results_root: Path | None = None) -> dict:
    """Run the judge on every labelled item of one split (never the examples, which it has seen) and compare."""
    if split == "examples":
        raise ValueError("the examples are in the judge's prompt: validate on tuning or test")
    pairs, verdicts = [], []
    for item in items:
        if item.get("split") != split or item.get("label") not in LABELS:
            continue
        folder = records.arm_dir(item["arm"], results_root)
        record = next((r for r in records.read(folder) if r["run_id"] == item["run_id"]), None)
        if record is None:
            raise FileNotFoundError(f"{item['run_id']}: no run record in {folder}")
        path = verdict_path(record)
        if current(path, judge):
            verdict = json.loads(path.read_text())
        else:
            verdict = judge_case(judge, case_of(record, root), backend)
            save(path, verdict)
        pairs.append((item["label"], verdict["verdict"]))
        verdicts.append({"run_id": item["run_id"], "label": item["label"], "verdict": verdict["verdict"],
                         "line": verdict.get("line")})
    return {"judge_id": judge.judge_id, "model": judge.model, "split": split, **rates(pairs), "items": verdicts}
