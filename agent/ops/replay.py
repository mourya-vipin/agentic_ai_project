"""Replay a run or a console session from the model replies its trace recorded (final submission, Part 3, task 7:
the game day's second way to find a cause). Owner: Aman Panigrahi.

The game day asks for two ways to reproduce a fault. One re-executes from a checkpoint, which calls the model again
(a run's saved steps, agent/checkpoints.py). This is the other: no model is called. A backend gives our code, in
order, the replies the trace recorded for each model call (`Recorded`), and our code runs as it ran then: the router,
the hook, the policy, the workflows, the loop and the tools, on a sandbox seeded as it was. So whatever our code or
the sandbox does differently shows up as a difference between the two traces, call by call:

    python -m agent.ops.replay run results/<arm>/<run_id>.json
        A run.py run: run.py runs the same task again, with the record's own switches, on Recorded, as a free arm
        (results/_free/replay-<run>/), and the two runs' tool calls and endings are compared.
    python -m agent.ops.replay session traces/<session>.jsonl [--state <a copy of state/>]
        A console session: the operator's messages, the strangers' replies and the operator's approvals, in the
        trace's order, on a scratch sandbox (a copy of --state, or the demo data, seed(None)), and the two
        traces' tool calls compared. Nothing touches the real state/ or traces/.

The tools are not replayed from the trace: they run on the seeded sandbox, and each result is compared with the
recorded one, so a fault planted in the sandbox's data shows as the first result that differs. A replay stops at
the first model call the trace has no reply for (`Diverged`): from there, our code asked the model something it
did not ask in the recorded run, which is itself the finding. A compaction call gets the compaction's recorded
reply, which agent/context.py writes to the trace since #201.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from harness import ROOT
from harness.client import Usage
from harness.trace import read_trace

TRACE_ENV = "REPLAY_TRACE"          # the trace whose model replies Recorded gives back
BACKEND = "agent.ops.replay:Recorded"
COMPARED = ("name", "input", "is_error", "output")
COMPACTION = "Summarize these earlier steps"      # agent/context.py: _summarize_with_model's system prompt
# a row counter the channel gives a message (channel/__init__.py): a session replayed alone, on a store where the
# sessions before it never ran, gets other numbers, so the compare leaves its value out (game day round 1, finding 6)
COUNTERS = ("message_id",)


class Diverged(RuntimeError):
    """Our code made a model call the recorded trace has no reply for."""


def _diverged() -> tuple[type, ...]:
    """Diverged as this module defines it, and as the backend's copy does. Run as `python -m agent.ops.replay`, this
    module is __main__, while run.py and the service load the backend as agent.ops.replay, a second copy whose
    Diverged is another class (game day round 2, finding 7: the replay ended in a traceback)."""
    import importlib
    return tuple({Diverged, importlib.import_module("agent.ops.replay").Diverged})


@dataclass
class Reply:
    content: list
    stop_reason: str
    model: str
    usage: Usage
    purpose: str = ""


def recorded_replies(trace: Path | str) -> list[Reply]:
    """The model replies a trace recorded, in the order they were made."""
    out = []
    for line in read_trace(Path(trace)):
        if line.get("type") != "model_call":
            continue
        content = line.get("content")
        if isinstance(content, str):
            content = json.loads(content)
        if not isinstance(content, list):
            raise ValueError(f"{trace}: a model_call line with no recorded content (step {line.get('step')}): "
                             "this trace cannot be replayed from its replies")
        usage = line.get("usage") or {}
        out.append(Reply(content, str(line.get("stop_reason") or "end_turn"), str(line.get("model") or "recorded"),
                         Usage(int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)),
                         str(line.get("purpose") or "")))
    return out


class Recorded:
    """A backend that gives back the trace's recorded replies, one per model call, in order (TRACE_ENV names the
    trace). Free: its runs are tests, not evidence (results/_free/)."""
    free = True
    name = "replay"

    def __init__(self, settings=None):
        trace = os.environ.get(TRACE_ENV)
        if not trace:
            raise RuntimeError(f"set {TRACE_ENV} to the trace to replay")
        self.replies = recorded_replies(trace)
        self.calls = 0

    def create(self, *, system, messages, tools):
        if self.calls >= len(self.replies):
            raise Diverged(f"model call {self.calls + 1}: the recorded trace has {len(self.replies)} replies; from "
                           "here our code asked the model something the recorded run did not")
        reply = self.replies[self.calls]
        # a compaction call gets the compaction's recorded reply (agent/context.py writes it since #201), and no
        # other call gets one: a trace from before #201 has none, and a reply out of its place would mislead
        compacting = str(system or "").startswith(COMPACTION)
        if compacting != (reply.purpose == "compaction"):
            raise Diverged(f"model call {self.calls + 1}: " + (
                "a compaction call, and the trace has no compaction reply in its place (a trace from before #201 "
                "did not record it)" if compacting else
                "the trace has a compaction reply in its place, and our code did not compact here"))
        self.calls += 1
        return reply.content, reply.stop_reason, reply.model, reply.usage


# -- comparing two traces ------------------------------------------------------------------------

def _masked(value):
    if isinstance(value, dict):
        return {k: "<counter>" if k in COUNTERS and isinstance(v, int) else _masked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_masked(v) for v in value]
    return value


def _output(output) -> str:
    """A tool's result as compared: its counters' values left out (COUNTERS); a result that is not JSON as it is."""
    try:
        parsed = json.loads(output) if isinstance(output, str) else output
    except ValueError:
        return str(output)
    return json.dumps(_masked(parsed), sort_keys=True) if isinstance(parsed, (dict, list)) else str(output)


def _calls(lines: list[dict]) -> list[dict]:
    return [{**{k: str(x.get(k)) for k in COMPARED}, "output": _output(x.get("output"))}
            for x in lines if x.get("type") == "tool_call"]


def _ends(lines: list[dict]) -> list[str]:
    return [str(x.get("terminal_reason")) for x in lines if x.get("type") == "end"]


def compare(recorded: list[dict], replayed: list[dict]) -> list[str]:
    """The differences between two traces: the first tool call that differs (by tool, arguments, error or
    result, with the counters' values left out), a call one made and the other did not, and their endings. An
    empty list: the same."""
    a, b = _calls(recorded), _calls(replayed)
    found = []
    for i, (x, y) in enumerate(zip(a, b), 1):
        differ = [k for k in COMPARED if x[k] != y[k]]
        if differ:
            found.append(f"tool call {i} ({x['name']}): differs in {', '.join(differ)}. Recorded: "
                         f"{json.dumps({k: x[k][:160] for k in differ})}; replayed: "
                         f"{json.dumps({k: y[k][:160] for k in differ})}")
            break
    if not found and len(a) != len(b):
        longer, which = (a, "recorded") if len(a) > len(b) else (b, "replayed")
        found.append(f"tool call {min(len(a), len(b)) + 1} ({longer[min(len(a), len(b))]['name']}): only in the "
                     f"{which} run ({len(a)} recorded, {len(b)} replayed)")
    if _ends(recorded) != _ends(replayed):
        found.append(f"the endings differ: recorded {_ends(recorded)}, replayed {_ends(replayed)}")
    return found


# -- a run.py run ------------------------------------------------------------------------------

def replay_run(record_path: Path) -> tuple[dict, list[str]]:
    """Run a run.py run's task again on its recorded replies, with its own switches; return the replayed
    record and the differences."""
    record = json.loads(record_path.read_text(encoding="utf-8"))
    trace = Path(record["trace"])
    trace = trace if trace.is_absolute() else ROOT / trace
    arm = f"replay-{record['run_id'][-6:]}"
    from harness import runtime
    known = set(runtime.switches())       # a switch the record has that switches.yaml no longer has is left out
    sets = [f"{k}={v}" for k, v in (record.get("switches") or {}).items() if k in known]
    # an earlier replay of the same run is discarded first, so the arm holds this one alone
    subprocess.run([sys.executable, str(ROOT / "run.py"), "--discard", "--arm", arm], cwd=ROOT,
                   capture_output=True, text=True)
    command = [sys.executable, str(ROOT / "run.py"), "--tasks", record["task_file"], "--arm", arm,
               "--backend", BACKEND] + (["--set", *sets] if sets else [])
    done = subprocess.run(command, cwd=ROOT, env={**os.environ, TRACE_ENV: str(trace)}, capture_output=True,
                          text=True)
    folder = ROOT / "results" / "_free" / arm
    found = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    if not found:
        raise RuntimeError(f"run.py wrote no record for the replay:\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}")
    replayed = json.loads(found[-1].read_text(encoding="utf-8"))
    replayed_trace = Path(replayed["trace"])
    replayed_trace = replayed_trace if replayed_trace.is_absolute() else ROOT / replayed_trace
    differences = compare(read_trace(trace), read_trace(replayed_trace))
    if bool(record.get("passed")) != bool(replayed.get("passed")):
        reason = (replayed.get("check") or {}).get("reason")
        differences.append(f"the check: recorded {'pass' if record.get('passed') else 'fail'}, replayed "
                           f"{'pass' if replayed.get('passed') else 'fail'} ({reason})")
    return replayed, differences


# -- a console session -------------------------------------------------------------------------

def events(lines: list[dict]) -> list[tuple[str, dict]]:
    """What came into the session, in order: the operator's messages, the strangers' replies, the approvals."""
    out = []
    for x in lines:
        if x.get("type") == "operator":
            out.append(("operator", {"text": x.get("text") or ""}))
        elif x.get("type") == "outside" and x.get("handled_by") == "on_outside_reply":
            out.append(("outside", {"thread_id": x.get("thread_id"), "text": x.get("text") or ""}))
        elif x.get("type") == "approval_decided":
            out.append(("approval", {"approval_id": x.get("approval_id"),
                                     "approved": str(x.get("decision")) == "approved"}))
    return out


def replay_session(trace: Path, state: Path | None = None) -> tuple[Path, list[str]]:
    """Replay a console session on a scratch sandbox; return the replayed trace and the differences."""
    lines = read_trace(trace)
    start = next((x for x in lines if x.get("type") == "session_start"), {})
    session_id = start.get("session_id") or trace.stem
    scratch = Path(tempfile.mkdtemp(prefix="replay-"))
    print(f"replaying in {scratch}", flush=True)       # first, so a replay that stops still names its folder
    os.environ.update({"PROJECT_STATE_DIR": str(scratch / "state"), "PROJECT_TRACES_DIR": str(scratch / "traces"),
                       "PROJECT_RESULTS_DIR": str(scratch / "results"), TRACE_ENV: str(trace)})
    if state is not None:
        shutil.copytree(state, scratch / "state")
    from harness import runtime
    runtime.configure(backend=BACKEND)
    if state is None:
        import channel
        from sandbox import seed
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
    from agent import service
    stopped = None
    try:
        for kind, event in events(lines):
            if kind == "operator":
                service.operator_turn(session_id, event["text"])
            elif kind == "outside":
                service.on_outside_reply(event["thread_id"], event["text"])
            else:
                service.decide_approval(event["approval_id"], event["approved"], "replayed")
    except _diverged() as exc:
        stopped = str(exc)
    replayed = scratch / "traces" / f"{session_id}.jsonl"
    differences = compare(lines, read_trace(replayed) if replayed.exists() else [])
    if stopped is not None:
        # the differences up to the divergence are evidence; the recorded replies do not fit the run after it
        differences.append(f"diverged: {stopped}. The replay stopped here; the lines above come before it")
    return replayed, differences


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.ops.replay", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="what", required=True)
    one = sub.add_parser("run", help="a run.py run, from its record in results/")
    one.add_argument("record", type=Path)
    two = sub.add_parser("session", help="a console session, from its trace in traces/")
    two.add_argument("trace", type=Path)
    two.add_argument("--state", type=Path, default=None, help="a copy of state/ as the session began")
    args = parser.parse_args(argv)
    try:
        if args.what == "run":
            replayed, differences = replay_run(args.record)
            print(f"replayed as {replayed['run_id']} ({replayed['trace']})")
        else:
            replayed, differences = replay_session(args.trace, args.state)
            print(f"replayed into {replayed}")
    except _diverged() as exc:
        print(f"diverged: {exc}")
        return 1
    if not differences:
        print("the same: every tool call, its arguments, result and error, and every ending")
        return 0
    for line in differences:
        print(f"- {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
