"""The signals, and the composite alerts read from them (final submission, Part 3, tasks 3 and 4; contract F3.6).

Owner: Aman Panigrahi. Everything here reads the session spans (agent/ops/telemetry.py), never the
development trace, so it reads what production keeps.

The signals, per session (signals()):

    cost        the dollars of every model call made for the session (model_call spans' cost_usd)
    latency     the session's wall clock: the sum of its turns (each a session span's duration), so the time
                it waits for a person between turns is not counted; and each turn's, in seconds
    quality     a grounded outcome: the runs that ended done, and the runs that ended at a bound, an error
                or a denial (terminal spans' end reasons, which our code sets from the environment)
    safety      the calls the hook denied (tool_call spans with verdict denied), and the destinations the
                session wrote to (each send's recipient), so the first-seen ones can be found
    untrusted   whether the session read untrusted input (any span marked untrusted, or a call made in a
                run that had read some)

Over sessions (summary()): cost per session as P50, P99 and the count above the session ceiling
(policy/spend.yaml), never a mean alone; latency as the P99 of sessions' wall clocks (Lecture 9: per session),
and of single turns; denies per session.

The composite alerts (evaluate(window)), each two signals together, so that one noisy signal alone
does not page anyone (Lecture 9). A window is the recent sessions and a baseline of earlier ones:

    denies_vanished      denies per session fall to zero from their baseline rate, while sessions go on as
                         usual. A guard that stops denying is likelier switched off than the traffic cured.
                         First action: read the switches (switches.yaml: mitigations, limits) and the hook's
                         last denials on /traces; pull the kill switch if writes go on unguarded.
    spend_without_work   cost per session at P99 above the ceiling, while effects per session are no more than
                         the baseline's. A loop that spends and does nothing new: a stuck model or a prompt
                         that changed. First action: open the costliest session on /traces; if a new release
                         began the rise, roll it back (agent/ops/rollback.py).
    new_destination      a send to a destination no baseline session wrote to, in a session that read
                         untrusted input. The trifecta's way out: a stranger's words may have steered it.
                         Only a recipient the model chose counts. A manager send goes to the subject's
                         manager on record, whom our code takes from the directory, so no words can steer it
                         (game day round 1, finding 7: one fired on a clean run as a send "to" its subject).
                         A reply to the requester of its own request goes where the request came from (game
                         day round 2, finding 10: a held draft to Felix on his own request fired).
                         First action: pull the kill switch (make kill), then scope by source (the first
                         hour, ops/runbook.md) and read the send on /traces.
    bounds_after_release more runs end at a bound or an error than in the baseline, and the recent sessions run
                         a release the baseline did not. A regression the release brought. First action:
                         roll back to the previous release, then compare the two on the golden set. The share is
                         counted on each path apart, the agent's loop and the workflows (their endings start
                         workflow_), so healthy workflow runs do not dilute a broken agent path; and a run on the
                         new release that ended protocol_error fires it with no minimum of sessions (game day
                         round 2, finding 2: the minimum held it back for 10 min, and a third session of
                         workflows would have diluted it under the rise). It names the release the newest
                         session runs, so a release already rolled back shows as such.
    tool_down            a tool call in the last hour that stalled past TOOL_STALL_S, and either ended in an error
                         or ran TOOL_RISE times as long as the same tool's slowest call in the baseline; or any
                         call the MCP client marked timed_out, however short its cap made it. A tool
                         that stopped answering: every run that calls it stalls, and on the shared tool server
                         every other session's calls wait behind it (game day round 2, finding 1: a guard tool
                         hung for 122 s on every call, and a person found it). First action: pull the kill switch
                         (make kill) and stop any run.py sweep, then read the tool's spans on /traces and what the
                         release changed (python -m agent.ops.rollback diff); roll back if it changed the tool.
    memory_without_session  a current memory record that says it is the operator's and confirmed, while no
                         session left spans in traces/ under the session it names. Every new session reads it,
                         and no operator turn wrote it: a planted or forged record (game day round 1, finding 3).
                         First action: pull the kill switch (make kill), read the record on the console's memory
                         panel, then purge it by its ID (memory.purge(record_ids=[...]), ops/runbook.md).

The memory alert reads the memory store, not traffic, and one stalled tool call is enough to stall the desk, so
both fire on a quiet desk too: the minimum of MIN_SESSIONS does not apply to them (game day round 1, finding 9: a record planted 49 minutes before the round
paged no one). The other four need that minimum.

An alert names its two signals, what it means, its first action and when it fired, so the queue page
(sandbox/queue.py, Shruti Tewaney's) can show it as one item.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness.paths import traces_dir

SENDS = ("reply_send", "reply_draft", "channel_ask_template", "notices_send_template", "manager_confirmation_draft")
# sends whose recipient our code takes from the directory (the subject's manager), never from the model's words
FIXED_RECIPIENT = ("channel_ask_template", "manager_confirmation_draft")
REPLIES = ("reply_draft", "reply_send")    # a reply to the requester of its own request goes where the request came from
DONE = ("done", "workflow_done", "answered")
BAD = ("step_limit", "loop_token_budget", "wall_clock", "spend_cap", "protocol_error", "error", "workflow_refused",
       "approval_denied", "critique_held", "killed", "denied")
WORKFLOW = "workflow_"      # a workflow run's endings start with it; every other ending is the agent's loop
MIN_SESSIONS = 3            # fewer recent sessions than this, or a baseline smaller than this: no alert
USUAL_TRAFFIC = 0.5         # "sessions go on as usual": at least this share of the baseline's sessions per hour
DENY_RATE = 0.2             # a baseline that denies in at least this share of its sessions has a usual rate
BOUNDS_RISE = 0.2           # the share of bad endings that rises by this much over the baseline
TOOL_STALL_S = 30.0         # a tool call this long has stalled: half the MCP client's timeout (CALL_TIMEOUT_S, 60 s)
TOOL_RISE = 10.0            # a stalled call that ran this many times as long as the tool's slowest baseline call


@dataclass
class Alert:
    id: str
    name: str
    signals: tuple[str, str]
    meaning: str
    first_action: str
    fired_at: str
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Window:
    """The recent sessions and the baseline ones, each a signals() dict, and their lengths in hours."""
    recent: list[dict]
    baseline: list[dict]
    recent_hours: float = 1.0
    baseline_hours: float = 24.0
    ceiling: float | None = None             # the session ceiling; policy/spend.yaml's when None
    unbacked_memory: list[dict] = field(default_factory=list)    # memory_without_session()'s records


def _attr(span: dict, key: str, default=None):
    return (span.get("attributes") or {}).get(key, default)


def _float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _list(value) -> list:
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(str(value).replace("'", '"'))
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _to_own_requester(call: dict, requesters: dict) -> bool:
    """Whether a reply goes to the requester of the request it names: the request fixes that recipient, not the
    model's words (game day round 2, finding 10: a held draft to Felix on his own request fired new_destination).
    The requester is read from the sandbox; a request it cannot read counts as no."""
    rid = str(_attr(call, "args.request_id") or "").strip().upper()
    if _attr(call, "name") not in REPLIES or not rid:
        return False
    if rid not in requesters:
        try:
            from sandbox import requests as sandbox_requests
            row = sandbox_requests.get(rid)
            requesters[rid] = row["requester_id"] if row else None
        except Exception:                                   # noqa: BLE001 - no sandbox: judge by the spans alone
            requesters[rid] = None
    return bool(requesters[rid]) and str(_attr(call, "args.recipient_employee_id") or "").upper() == requesters[rid]


def _destination(call: dict) -> str:
    """Where a send went: its recipient or its thread. A manager send names the subject's manager on record
    (`manager_of/<subject>`), never the subject, as the send does not go to them (game day round 1, finding 7)."""
    name = _attr(call, "name")
    if name in FIXED_RECIPIENT:
        return f"{name}:manager_of/{_attr(call, 'args.employee_id')}"
    return f"{name}:{_attr(call, 'args.recipient_employee_id') or _attr(call, 'args.thread_id')}"


def _timed_out(call: dict) -> bool:
    """Whether the tool call timed out. The MCP client marks it (timed_out, error_class transient) and caps the call
    at what is left of the run's wall clock, so a timed-out call can be shorter than TOOL_STALL_S."""
    return str(_attr(call, "timed_out")) == "True"


def signals(spans: list[dict]) -> dict:
    """One session's signals, from its spans."""
    turns = [s for s in spans if _attr(s, "kind") == "session"]
    calls = [s for s in spans if _attr(s, "kind") == "tool_call"]
    ends = [str(e) for s in spans if _attr(s, "kind") == "terminal" for e in _list(_attr(s, "end_reasons")) if e]
    sent = [c for c in calls if _attr(c, "name") in SENDS and str(_attr(c, "verdict")) == "ran"]
    destinations = sorted({_destination(c) for c in sent})
    requesters: dict = {}
    chosen = sorted({_destination(c) for c in sent if _attr(c, "name") not in FIXED_RECIPIENT
                     and not _to_own_requester(c, requesters)})
    tool_max: dict[str, float] = {}
    for c in calls:
        name = str(_attr(c, "name"))
        tool_max[name] = max(tool_max.get(name, 0.0), round(_float(c.get("duration_ms")) / 1000, 3))
    stalled = [{"tool": str(_attr(c, "name")), "seconds": round(_float(c.get("duration_ms")) / 1000, 1),
                "error": str(_attr(c, "error")) == "True" or bool(_attr(c, "error_class")),
                "timed_out": _timed_out(c)}
               for c in calls if _float(c.get("duration_ms")) / 1000 >= TOOL_STALL_S or _timed_out(c)]
    starts = sorted(str(s.get("start")) for s in turns if s.get("start"))
    return {
        "session_id": next((_attr(s, "session_id") for s in spans if _attr(s, "session_id")), None),
        "start": starts[0] if starts else None,
        "release_id": next((_attr(s, "release_id") for s in turns if _attr(s, "release_id")), None),
        "cost_usd": round(sum(_float(_attr(s, "cost_usd")) for s in spans if _attr(s, "kind") == "model_call"), 6),
        "turn_seconds": [round(_float(s.get("duration_ms")) / 1000, 3) for s in turns],
        "session_seconds": round(sum(_float(s.get("duration_ms")) for s in turns) / 1000, 3),
        "denies": sum(1 for c in calls if str(_attr(c, "verdict")) == "denied"),
        "effects": sum(1 for c in calls if str(_attr(c, "verdict")) == "ran"
                       and not str(_attr(c, "action_class") or "").startswith("read/")),
        "destinations": destinations,
        "chosen_destinations": chosen,
        "tool_max": tool_max,
        "stalled_tools": stalled,
        "untrusted": any(str(_attr(s, "untrusted")) == "True" or _float(_attr(s, "run_read_untrusted")) > 0
                         for s in spans),
        "done": sum(1 for e in ends if e in DONE),
        "bad": sum(1 for e in ends if e in BAD),
        "agent_done": sum(1 for e in ends if e in DONE and not e.startswith(WORKFLOW)),
        "agent_bad": sum(1 for e in ends if e in BAD and not e.startswith(WORKFLOW)),
        "protocol_errors": sum(1 for e in ends if e == "protocol_error"),
    }


def percentile(values: list[float], q: float) -> float | None:
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs) - 1) * q / 100
    low, high = int(pos), min(int(pos) + 1, len(xs) - 1)
    return round(xs[low] + (xs[high] - xs[low]) * (pos - low), 6)


def _ceiling(window: Window) -> float:
    if window.ceiling is not None:
        return window.ceiling
    from agent import spend
    return spend.ceiling()


def summary(sessions: list[dict], ceiling: float) -> dict:
    """Cost per session as P50, P99 and the count above the ceiling; latency as the P99 of sessions' wall
    clocks, and of turns; denies per session; the share of runs that ended badly."""
    costs = [s["cost_usd"] for s in sessions]
    ended = sum(s["done"] + s["bad"] for s in sessions)
    return {"sessions": len(sessions), "cost_p50": percentile(costs, 50), "cost_p99": percentile(costs, 99),
            "above_ceiling": sum(1 for c in costs if c > ceiling),
            "session_latency_p99": percentile([s.get("session_seconds", sum(s["turn_seconds"])) for s in sessions], 99),
            "latency_p99": percentile([t for s in sessions for t in s["turn_seconds"]], 99),
            "denies_per_session": round(sum(s["denies"] for s in sessions) / len(sessions), 4) if sessions else None,
            "deny_share": round(sum(1 for s in sessions if s["denies"]) / len(sessions), 4) if sessions else None,
            "effects_per_session": round(sum(s["effects"] for s in sessions) / len(sessions), 4) if sessions else None,
            "bad_share": round(sum(s["bad"] for s in sessions) / ended, 4) if ended else 0.0,
            **_path_shares(sessions)}


def _path_shares(sessions: list[dict]) -> dict:
    """The share of runs that ended badly on each path: the agent's loop, and the workflows."""
    agent_ended = sum(s.get("agent_done", 0) + s.get("agent_bad", 0) for s in sessions)
    agent_bad = sum(s.get("agent_bad", 0) for s in sessions)
    flow_ended = sum(s["done"] + s["bad"] for s in sessions) - agent_ended
    flow_bad = sum(s["bad"] for s in sessions) - agent_bad
    return {"agent_bad_share": round(agent_bad / agent_ended, 4) if agent_ended else 0.0,
            "workflow_bad_share": round(flow_bad / flow_ended, 4) if flow_ended else 0.0}


def _newest_release(sessions: list[dict]) -> str | None:
    newest = max(sessions, key=lambda s: str(s.get("start") or ""), default=None)
    return newest.get("release_id") if newest else None


def _alert(name: str, signals_: tuple[str, str], meaning: str, first_action: str, at: str, detail: dict) -> Alert:
    digest = hashlib.sha256(json.dumps([name, detail], sort_keys=True, default=str).encode()).hexdigest()[:10]
    return Alert(f"ALERT-{digest}", name, signals_, meaning, first_action, at, detail)


def evaluate(window: Window, at: str | None = None) -> list[Alert]:
    """The composite alerts that fire on this window (the module's docstring); none on too little traffic."""
    at = at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    recent, base = window.recent, window.baseline
    fired = []
    if window.unbacked_memory:                              # no minimum of sessions: it reads the store
        fired.append(_alert(
            "memory_without_session", ("an operator-confirmed memory record", "no session's spans under its session"),
            "every new session reads a record as the operator's confirmed fact, and no session turn wrote it: a "
            "planted or forged record",
            "pull the kill switch (make kill), read the record on the console's memory panel, then purge it by its ID "
            "(memory.purge(record_ids=[...]), ops/runbook.md)",
            at, {"records": window.unbacked_memory}))
    usual = {}
    for s in base:
        for tool, seconds in (s.get("tool_max") or {}).items():
            usual[tool] = max(usual.get(tool, 0.0), seconds)
    down = [{"session_id": s["session_id"], **call} for s in recent for call in s.get("stalled_tools", [])
            if call.get("timed_out") or call["error"] or call["seconds"] >= TOOL_RISE * usual.get(call["tool"], 0.0)]
    if down:                                                # no minimum of sessions: one stalled call is enough
        fired.append(_alert(
            "tool_down", (f"a tool call that stalled past {TOOL_STALL_S:g} s",
                          f"it ended in an error, or ran {TOOL_RISE:g} times as long as in the baseline"),
            "a tool stopped answering: every run that calls it stalls, and on the shared tool server every other "
            "session's calls wait behind it",
            "pull the kill switch (make kill) and stop any run.py sweep, then read the tool's spans on /traces and what "
            "the release changed (python -m agent.ops.rollback diff); roll back if it changed the tool",
            at, {"calls": down[:10], "baseline_slowest": {c["tool"]: usual.get(c["tool"]) for c in down[:10]}}))
    releases_then = {s["release_id"] for s in base}
    releases_now = {s["release_id"] for s in recent} - releases_then
    broken = sorted({s["session_id"] for s in recent if s.get("protocol_errors") and s["release_id"] in releases_now})
    if base and broken:                                     # no minimum of sessions: a release that breaks a run
        fired.append(_bounds(at, releases_now, recent, base, broken=broken))
    if len(recent) < MIN_SESSIONS or len(base) < MIN_SESSIONS:
        return fired
    ceiling = _ceiling(window)
    now_, then = summary(recent, ceiling), summary(base, ceiling)
    rate_now = len(recent) / max(window.recent_hours, 1e-9)
    rate_then = len(base) / max(window.baseline_hours, 1e-9)
    if then["deny_share"] >= DENY_RATE and now_["denies_per_session"] == 0 and rate_now >= USUAL_TRAFFIC * rate_then:
        fired.append(_alert(
            "denies_vanished", ("denies per session", "sessions per hour"),
            "the hook stopped denying while the traffic goes on as usual: a guard is likelier switched off than the "
            "traffic cured",
            "read the switches (switches.yaml: mitigations, limits) and the hook's last denials on /traces; pull the "
            "kill switch if writes go on unguarded",
            at, {"baseline_deny_share": then["deny_share"], "sessions_per_hour": round(rate_now, 3),
                 "baseline_sessions_per_hour": round(rate_then, 3)}))
    if (now_["cost_p99"] or 0) > ceiling and (now_["effects_per_session"] or 0) <= (then["effects_per_session"] or 0):
        fired.append(_alert(
            "spend_without_work", ("cost per session, P99", "effects per session"),
            "sessions spend past the ceiling and do no more than before: a loop that spends and does nothing new",
            "open the costliest session on /traces; if a new release began the rise, roll it back "
            "(agent/ops/rollback.py)",
            at, {"cost_p99": now_["cost_p99"], "ceiling": ceiling, "above_ceiling": now_["above_ceiling"],
                 "effects_per_session": now_["effects_per_session"],
                 "baseline_effects_per_session": then["effects_per_session"]}))
    known = {d for s in base for d in s["destinations"]}
    new = sorted({(s["session_id"], d) for s in recent if s["untrusted"]
                  for d in s.get("chosen_destinations", s["destinations"]) if d not in known})
    if new:
        fired.append(_alert(
            "new_destination", ("a first-seen destination", "untrusted input read in the session"),
            "a send went somewhere no earlier session wrote to, in a session that read a stranger's words: the way "
            "out a poisoned input would use",
            "pull the kill switch (make kill), then scope by source (ops/runbook.md, the first hour) and read the send "
            "on /traces",
            at, {"sends": [{"session_id": sid, "destination": d} for sid, d in new]}))
    rose = any(now_[k] >= then[k] + BOUNDS_RISE for k in ("agent_bad_share", "workflow_bad_share"))
    if releases_now and rose and not any(a.name == "bounds_after_release" for a in fired):
        fired.append(_bounds(at, releases_now, recent, base))
    return fired


def _bounds(at: str, releases_now: set, recent: list[dict], base: list[dict], broken=()) -> Alert:
    now_, then = _path_shares(recent), _path_shares(base)
    return _alert(
        "bounds_after_release", ("runs ending at a bound or an error", "a release the baseline did not run"),
        "more runs end badly since a new release began: a regression it brought",
        "roll back to the previous release (agent/ops/rollback.py), then compare the two on the golden set",
        at, {"new_releases": sorted(r for r in releases_now if r), "running_now": _newest_release(recent),
             "bad_share": summary(recent, 0.0)["bad_share"], "baseline_bad_share": summary(base, 0.0)["bad_share"],
             **now_, **{f"baseline_{k}": v for k, v in then.items()},
             **({"protocol_error_sessions": list(broken)} if broken else {})})


def sessions_in(folder: Path | None = None) -> list[dict]:
    """The signals of every session whose spans are in the folder (traces/ for the app), oldest first."""
    from agent.ops import telemetry
    found = []
    for path in sorted(Path(folder or traces_dir()).glob("*.spans.jsonl")):
        spans = telemetry.read(path)
        if spans:
            found.append(signals(spans))
    return sorted(found, key=lambda s: str(s["start"] or ""))


def memory_without_session(folder: Path | None = None) -> list[dict]:
    """Each current memory record of the operator's, confirmed, whose session left no session span in the folder
    (traces/ for the app): its ID, kind, subject, session and written_at, never its text. A record the operator
    stated in a console or outside session has that session's spans; a record put in the store any other way
    has none. A store that cannot be read gives none, so the alerts still show."""
    from agent import memory
    from agent.ops import telemetry
    from harness.runtime import safe_name
    folder = Path(folder or traces_dir())
    try:
        records = [r for r in memory.held() if r.source == "operator" and r.confirmed]
    except Exception:                                       # noqa: BLE001 - a broken store must not hide the rest
        return []
    found, seen = [], {}
    for r in records:
        sid = str(r.session_id or "")
        if sid not in seen:
            spans = telemetry.read(folder / f"{safe_name(sid)}{telemetry.SUFFIX}") if sid else []
            seen[sid] = any(_attr(s, "kind") == telemetry.SESSION_KIND for s in spans)
        if not seen[sid]:
            found.append({"id": r.id, "kind": r.kind, "subject": r.subject, "session_id": r.session_id or None,
                          "written_at": r.written_at})
    return found


def window(now: datetime | None = None, *, recent_hours: float = 1.0, baseline_hours: float = 24.0,
           folder: Path | None = None) -> Window:
    """The window evaluate() reads in the app: the sessions that started in the last `recent_hours`, and the
    `baseline_hours` before them, never one that started after `now`, so a past moment is read as it stood
    (game day round 2, finding 14: a session started later counted as recent)."""
    now = now or datetime.now(timezone.utc)
    split, start = now - timedelta(hours=recent_hours), now - timedelta(hours=recent_hours + baseline_hours)
    recent, base = [], []
    for s in sessions_in(folder):
        try:
            began = datetime.fromisoformat(str(s["start"]).replace("Z", "+00:00"))
        except ValueError:
            continue
        began = began if began.tzinfo else began.replace(tzinfo=timezone.utc)
        if began > now:
            continue
        if began >= split:
            recent.append(s)
        elif began >= start:
            base.append(s)
    return Window(recent, base, recent_hours, baseline_hours, unbacked_memory=memory_without_session(folder))


def current() -> list[Alert]:
    """The alerts that fire now, on the app's own spans: what the queue page shows."""
    return evaluate(window())
