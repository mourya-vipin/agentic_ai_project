"""The tool registry: every tool call goes through it, the model's and our code's.

Owner: Vipin Mourya.

    registry = get_registry()
    tools = registry.definitions(["directory_get_employee", "access_grant"])
    result = registry.call("access_grant", args, CallContext(session_id, step, "model", "nonstandard_request"))

call() does, in order (Lecture 3, slides 22 to 42):

    0. kill switch agent/control.py's killed(), before anything else, so that every call ends
                   its run with end reason "killed" while the desk is switched off, even one
                   the boundary would reject (policy/hook.py asks it again, first)
       provenance  the untrusted input the run has read so far (agent/provenance.py) goes on
                   ctx.untrusted, so the hook and the memory write read it from our code
    1. protocol    an unknown tool, a tool this caller may not use, or arguments that
                   are not an object: logged, and the model gets a short generic answer
    2. boundary    the arguments against the tool's rules (agent/tools/rules.py) and its
                   definition's schema; a rejection is an execution error with its repair fact
    3. hook        policy/hook.py's policy_hook: the kill switch, the stop, the action class,
                   the policy's columns, stated limits and the disclosure line; a hook that
                   raises denies the call, except AskApproval, which hands it to
                   agent/approvals.py and ends the turn awaiting_approval
    4. key         derived for every write from the intended action, never from the model
    5. run         a transient failure is retried in code, with backoff, up to MAX_ATTEMPTS,
                   and never once the desk is switched off: each retry asks the switch again.
                   A call gets mcp_client.CALL_TIMEOUT_S, or what is left of its run's wall
                   clock (ctx.deadline) if less; one that does not answer in it is not sent
                   again, and the model is told it timed out, not that the tool does not exist
    6. result      checked against the tool's declared shape before the model sees it; a
                   mitigation that is on may narrow a read's result, or refuse a read outside the
                   run's case (policy/mitigations.py: filter_result)
    7. cap         what the model reads is at most MAX_CHARS, and says so when cut; a
                   successful write goes in its run's journal (agent/checkpoints.py), and a
                   result that carries a stranger's words is noted in agent/provenance.py
    8. record      the trace's tool_call line, with the key, attempts, latency and cost, and
                   the release the server that ran it had loaded (server_release)

Callers never write a tool_call line of their own: call() traces each call.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field

import channel
from agent import mcp_client, notes, provenance
from agent.ops import telemetry
from agent.errors import EndRun, ToolError
from agent.tools import definitions as _rewrite
from agent.tools import impl, rules
from harness import runtime
from harness.paths import RESULTS_ENV, STATE_ENV, TRACES_ENV, results_dir, state_dir, traces_dir
from harness.schema import errors as schema_errors
from policy import mitigations
from policy.hook import KILLED, KILLED_TEXT, AskApproval, Denied, policy_hook
from sandbox import access, db

CALLERS = ("model", "workflow", "executor")
GENERIC_PROTOCOL = "No tool by that name ran. Use only the tools in your definitions."
DENIED = "Denied before running: the pre-call check failed. Nothing was changed; do not retry this call."
BAD_RESULT = "The tool returned a result in an unexpected form, so nothing more is known. Do not assume it worked."
# a call that did not answer in its time (game day round 2, finding 3): it exists, it timed out, and a second
# try would hang the same way, so the model tells the operator; the run's wall clock ends the run, not this
TIMED_OUT = ("{tool} did not answer in {limit} ({secs:.0f} s), {effect}. It is not answering now: do not call it "
             "again in this run. Tell the operator that {tool} is not answering, and what is left undone.")
NOT_RUN = ("{tool} was not run: {why}. Do not call it again in this run. Tell the operator that {tool} could not "
           "be run, and what is left undone.")
MAX_ATTEMPTS = 3          # a transient failure: the first try and two retries
BACKOFF_S = 0.05          # waits 0.05 s, then 0.1 s
MAX_CHARS = 4000          # the most one call returns to the model
REPAIR_CHARS = 400        # the most an error's repair fact takes


AWAITING_APPROVAL = "awaiting_approval"      # the end reason of a turn whose call waits for the operator
TRANSPORTS = ("mcp", "local")                # local: in this process, for tests that replace a sandbox function
ORIGINS = ("agent", "workflow", "operator_command", "program")


def allow_all(tool: str, args: dict, ctx) -> None:
    """Milestone 1's pre-call hook: it allows every call. Tests that measure the registry
    alone use it; every other registry runs policy/hook.py's policy_hook."""


@dataclass
class CallContext:
    session_id: str               # what runtime gives the turn
    step: int                     # the loop's step, or the workflow's step number
    caller: str                   # one of CALLERS
    use_case: str                 # "standard_grant", "nonstandard_request", ...
    plan_step: int | None = None  # set by the executor only
    request_id: str | None = None
    call_id: str | None = None    # the model's tool_use id, when the model made the call
    run_key: str | None = None    # f"{session_id}#{run_no}" (agent/checkpoints.py); set by every caller
    origin: str = "agent"         # one of ORIGINS: who asked for the call
    action_class: str | None = None   # filled in by the hook; logged on the tool_call line
    approved: bool = False        # set by the hook only, when an approval covers this exact call
    # each untrusted input the run has read so far, {source, id, via} (agent/provenance.py): set by
    # the registry before the hook, from what our code recorded, never from what the model says
    untrusted: list[dict] = field(default_factory=list)
    # time.time() at which the run's wall clock runs out, set by its caller (the loop): a tool call
    # gets no longer than what is left of it, so one hung call cannot run a run past its bound
    deadline: float | None = None


@dataclass
class ToolResult:
    content: str                     # JSON text the model reads (capped, and says so when cut)
    data: dict | list | None = None  # the parsed result, for code callers
    is_error: bool = False
    error_class: str | None = None   # "transient" | "permanent" | "protocol"
    retryable: bool = False
    key: str | None = None
    latency_s: float = 0.0
    end_reason: str | None = None    # set when the call must end the loop: "critique_held", "protocol_error", "killed"


def canonical(value):
    """A value in one standard form, so the same intended action always hashes the same."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text.upper() if text.upper().startswith("SYN-") else text.lower()


def derive_key(tool: str, args: dict, ctx: CallContext) -> str:
    """Lecture 3, slide 38: from the run, the plan step it serves, the tool and the arguments
    that name the effect; never from text the model writes, so a reworded retry gets the same key.

    The run is its run key when the caller set one: one run's writes, not the whole console
    session's, so a later run that makes the same change again gets a new key. The run key
    alone, never the console session the call happens in, so a run resumed from another
    session (an approval or /answer given there) replays its writes with the same keys and a
    send goes out once. With no run key, the run is the stamp (the console session in the app,
    the run ID in run.py), as in Milestone 1."""
    effect = {name: canonical(args.get(name)) for name in impl.EFFECT_ARGS[tool]}
    run = ["run", ctx.run_key] if ctx.run_key is not None else db.current_stamp()
    material = [run, "-" if ctx.plan_step is None else str(ctx.plan_step), tool, effect]
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()[:32]


class Registry:
    def __init__(self, definitions: list[dict] | None = None, aliases: dict[str, str] | None = None,
                 apply_switches: bool = True, transport: str = "mcp"):
        if transport not in TRANSPORTS:
            raise ValueError(f"transport is one of {TRANSPORTS}, not {transport!r}")
        self.transport = transport
        self._tool_state: dict = {}      # what a tool counts across calls (the critique's rounds), kept here
        self._offered: dict[str, list[str]] = {}   # run -> the tools its use case is offered (deferred loading)
        self._found: dict[str, list[str]] = {}     # run -> the tools its searches found, in order
        self._unnoted: dict[str, list[dict]] = {}  # run -> untrusted reads the store could not keep
        self._verdicts: dict[int, dict] = {}      # each call's verdict, for its span (call → _record)
        self.served_by: int | None = None
        self.served_release: str | None = None   # the release the server that ran the last call had loaded
        self._definitions = definitions if definitions is not None else _rewrite.DEFINITIONS
        self._aliases = aliases if aliases is not None else _rewrite.ALIASES
        self._by_canonical = {self._aliases.get(d["name"], d["name"]): d for d in self._definitions}
        self.hooks = [policy_hook]
        # False sends the definitions exactly as written: the first draft is measured as it was,
        # never with the rewrite's strict mode or examples on it.
        self.apply_switches = apply_switches

    # -- deferred loading (Lecture 3, slides 24 and 25) ---------------------------------------------

    def offer(self, scope: str, tool_names: list[str]) -> None:
        """The tools a run's use case is offered: all a search may find for it."""
        self._offered[scope] = [self.resolve(n) or n for n in tool_names]

    def _not_offered(self, canon: str, ctx) -> bool:
        """Whether a model's call names a tool its run was not offered. Before, the list decided only
        which definitions the model read, so a model that named another tool had it run: a U4 run
        could call a tool its use case's list does not hold, such as U6's access_revoke_all. None of the
        2,387 model calls in results/ named a tool outside its list. A run with no offer recorded in
        this process, such as the loop's saved call made again after a restart (_make_approved_calls,
        _finish_approved_calls, _finish_the_step) or exits.settle's retry, is checked against its use
        case's list (agent/router.py: TOOLS), which is what offer records. A tool tools_search found is
        on that list too: a search finds only among the tools offered (Aman Panigrahi's review)."""
        offered = self._offered.get(ctx.run_key or ctx.session_id)
        if offered is None and ctx.caller == "model":
            from agent.router import TOOLS          # here, not at the top: the router imports the registry
            offered = TOOLS.get(ctx.use_case)
        if ctx.caller != "model" or offered is None or canon in offered or canon == "tools_search":
            return False
        return not (canon == "code_run" and str(runtime.switch(f"code_calls.{ctx.use_case}", "off")) == "on")

    def found(self, scope: str) -> list[str]:
        """The tools this run's searches have found so far, in the order found."""
        return list(self._found.get(scope, []))

    def resolve(self, name: str) -> str | None:
        """The canonical name for a first-draft or canonical name, or None."""
        canon = self._aliases.get(name, name)
        return canon if canon in impl.TOOLS else None

    def definitions(self, names: list[str] | None = None) -> list[dict]:
        """The tool definitions the model reads, always in the same order (sorted by
        the name the model sees). `names` are canonical names; None means every tool a
        model may call."""
        wanted = list(self._by_canonical) if names is None else [self.resolve(n) or n for n in names]
        chosen = [self._by_canonical[n] for n in wanted if n in self._by_canonical]
        if not self.apply_switches:
            return sorted(({k: v for k, v in d.items() if k != "examples"} for d in chosen), key=lambda d: d["name"])
        return sorted((_as_sent(d, self._aliases.get(d["name"], d["name"])) for d in chosen), key=lambda d: d["name"])

    def call(self, name: str, args: dict, ctx: CallContext) -> ToolResult:
        """One tool call, through steps 0 to 8, in a span of its own (agent/ops/telemetry.py): its name,
        arguments, result, latency and error; the hook's verdict and action class; and which values came
        from untrusted input (the requests a result carries). A program's calls are spans inside its own."""
        canon = self.resolve(name) if isinstance(name, str) else None
        with telemetry.step("tool_call", name=canon or name, args=args if isinstance(args, dict) else {"_raw": args},
                            run_key=ctx.run_key, caller=ctx.caller, use_case=ctx.use_case, origin=ctx.origin) as span:
            try:
                result = self._call(name, args, ctx)
            finally:
                how = self._verdicts.pop(id(ctx), {})     # never left behind for a later call's ctx
            carried = provenance.from_result(canon, result.data) if canon and not result.is_error else []
            span.set(result=result.content, error=result.is_error, error_class=result.error_class,
                     end_reason=result.end_reason, key=result.key, action_class=ctx.action_class,
                     approved=ctx.approved, verdict=how.get("verdict", "ran"), attempts=how.get("attempts", 0),
                     transport=self.transport, tool_release_id=self.served_release,
                     timed_out=how.get("timed_out") or None, untrusted=bool(carried),
                     source=",".join(f"{kind}/{rid}" for kind, rid in carried) or None,
                     run_read_untrusted=len(ctx.untrusted))
            return result

    def _call(self, name: str, args: dict, ctx: CallContext) -> ToolResult:
        start = time.monotonic()
        self.served_by = self.served_release = None
        # 0. the kill switch: the whole desk is off, so no call runs and the run ends "killed"
        off = _switched_off(ctx, name)
        if off is not None:
            return self._record(name, self.resolve(name), args if isinstance(args, dict) else {"_raw": args},
                                ctx, off, start, denied=True)
        # provenance: what the run has read, from our own record of it, before anything decides
        with telemetry.step("state_read", store="provenance", run_key=ctx.run_key) as read:
            ctx.untrusted = _merged(_merged(ctx.untrusted, provenance.for_call(ctx)), self._unnoted.get(_scope(ctx), []))
            read.set(records=len(ctx.untrusted), untrusted=bool(ctx.untrusted),
                     source=",".join(f"{r['source']}/{r['id']}" for r in ctx.untrusted) or None)
        canon = self.resolve(name)
        # 1. protocol: for us, not the model (slide 34). A model's call must also be one its run was
        # offered: its use case's list (offer), the search tool, and code_run where its switch is on
        if canon is None or ctx.caller not in impl.TOOLS[canon][1] or not isinstance(args, dict) \
                or self._not_offered(canon, ctx):
            runtime.trace(ctx.session_id).event("protocol_error", tool=name, caller=ctx.caller,
                                                use_case=ctx.use_case, step=ctx.step)
            result = ToolResult(GENERIC_PROTOCOL, is_error=True, error_class="protocol")
            return self._record(name, canon, args if isinstance(args, dict) else {"_raw": args}, ctx, result, start)
        run, _, writes = impl.TOOLS[canon]
        # 2. boundary
        fixed, problems = rules.check_args(canon, args)
        definition = self._by_canonical.get(canon)
        if ctx.caller == "model" and definition is not None:
            named = {p.split(" ", 1)[0] for p in problems}       # a field the rules already named is said once
            schema = definition["input_schema"]
            if runtime.switch(f"strict.{canon}", "off") == "on":
                schema = _strict_schema(schema, enums=False)     # its nulls, as sent; the tool names the closest groups
            problems += [e for e in schema_errors(fixed, schema)     # after the case is normalized
                         if e.split(":", 1)[0].split("[", 1)[0] not in named]
        if problems:
            message = (f"{canon} did not run: " + "; ".join(dict.fromkeys(p.rstrip(". ") for p in problems))
                       + ". Fix the arguments and "
                       "call again; the same arguments will fail the same way.")
            result = ToolResult(_cap(message, REPAIR_CHARS), is_error=True, error_class="permanent")
            return self._record(name, canon, args, ctx, result, start, rejected=True)
        # 3. the pre-call hooks, failing closed: any exception but AskApproval denies the call
        for hook in self.hooks:
            try:
                hook(canon, fixed, ctx)
            except AskApproval as ask:
                done = self._already_done(canon, fixed, ctx) if writes else None
                if done is not None:
                    return self._record(name, canon, args, ctx, done, start, reused=True)
                approvals = _approvals()
                if approvals is None:
                    # without the gate, the call is refused: failing closed. Before, it ran unapproved
                    # and only each gated effect's tool refused it (a review, 2026-11-21)
                    runtime.trace(ctx.session_id).event("approval_unavailable", tool=canon,
                                                        action_class=ask.action_class, run_key=ctx.run_key)
                    return self._record(name, canon, args, ctx, ToolResult(
                        _cap(f"{canon} needs the operator's approval ({ask.action_class}), and the approval gate "
                             "is not available, so nothing ran. Do not retry this call.", REPAIR_CHARS),
                        is_error=True, error_class="permanent"), start, denied=True)
                approval_id = approvals.request(ctx, canon, fixed, ask.action_class, ask.facts)
                result = ToolResult(f"Waiting for the operator's approval {approval_id}. Nothing has run; end the "
                                    "turn here.", end_reason=AWAITING_APPROVAL)
                return self._record(name, canon, args, ctx, result, start, awaiting=approval_id)
            except Exception as exc:  # any other failure of the hook denies the call
                runtime.trace(ctx.session_id).event("hook_denied", tool=canon, hook=getattr(hook, "__name__", "hook"),
                                                    action_class=ctx.action_class, run_key=ctx.run_key,
                                                    error=f"{type(exc).__name__}: {exc}"[:300])
                if isinstance(exc, Denied) and exc.reason == KILLED:
                    # the desk is switched off: the run ends here, and nothing retries the call
                    return self._record(name, canon, args, ctx, _killed_result(), start, denied=True)
                # a denial with a next step says it; a hook that broke gets the generic answer
                message = exc.repair if isinstance(exc, Denied) and exc.repair else \
                    exc.message if isinstance(exc, ToolError) else DENIED
                return self._record(name, canon, args, ctx,
                                    ToolResult(_cap(message, REPAIR_CHARS), is_error=True, error_class="permanent"),
                                    start, denied=True)
        # 4. the key, derived here for every write
        key = derive_key(canon, fixed, ctx) if writes else None
        # 5. run, retrying transient failures in code (slide 36)
        attempts = 0
        while True:
            attempts += 1
            try:
                data = self._run(canon, run, fixed, ctx, key)
                break
            except mcp_client.CallTimeout as exc:
                runtime.trace(ctx.session_id).event("mcp_timeout", tool=canon, run_key=ctx.run_key,
                                                    timeout_s=round(exc.timeout_s, 1), capped=exc.capped, sent=exc.sent)
                result = ToolResult(_cap(_timed_out(canon, exc, writes), REPAIR_CHARS), is_error=True,
                                    error_class="transient", key=key)
                return self._record(name, canon, args, ctx, result, start, attempts=attempts, timed_out=True)
            except mcp_client.ServerError as exc:
                runtime.trace(ctx.session_id).event("mcp_error", tool=canon, error=str(exc)[:300])
                result = ToolResult(GENERIC_PROTOCOL, is_error=True, error_class="protocol", key=key)
                return self._record(name, canon, args, ctx, result, start, attempts=attempts)
            except access.TransientError as exc:
                if attempts < MAX_ATTEMPTS:
                    time.sleep(BACKOFF_S * 2 ** (attempts - 1))
                    stopped = _switched_off(ctx, canon)      # a pull during the wait: no retry
                    if stopped is not None:
                        stopped.key = key
                        return self._record(name, canon, args, ctx, stopped, start, attempts=attempts, denied=True)
                    continue
                result = ToolResult(_cap(f"{exc}. Tried {attempts} times; a retry later can work.", REPAIR_CHARS),
                                    is_error=True, error_class="transient", retryable=True, key=key)
                return self._record(name, canon, args, ctx, result, start, attempts=attempts)
            except EndRun as exc:
                result = ToolResult(_cap(exc.message, REPAIR_CHARS), is_error=True, error_class=exc.error_class,
                                    key=key, end_reason=exc.end_reason)
                return self._record(name, canon, args, ctx, result, start, attempts=attempts)
            except ToolError as exc:
                message = exc.message if exc.retryable or "same way" in exc.message else \
                    f"{exc.message} A retry of the same call will fail the same way."
                result = ToolResult(_cap(message, REPAIR_CHARS), is_error=True, error_class=exc.error_class,
                                    retryable=exc.retryable, key=key)
                return self._record(name, canon, args, ctx, result, start, attempts=attempts)
            except (access.NotFound, KeyError, ValueError) as exc:
                message = exc.args[0] if exc.args else str(exc)
                result = ToolResult(_cap(f"{message}. The same arguments will fail the same way.", REPAIR_CHARS),
                                    is_error=True, error_class="permanent", key=key)
                return self._record(name, canon, args, ctx, result, start, attempts=attempts)
        # 6. the result, against its declared shape
        bad = rules.check_result(canon, data)
        if bad:
            runtime.trace(ctx.session_id).event("result_invalid", tool=canon, problems=bad)
            result = ToolResult(BAD_RESULT, is_error=True, error_class="permanent", key=key)
            return self._record(name, canon, args, ctx, result, start, attempts=attempts)
        if not writes:
            data, refused = mitigations.filter_result(canon, data, ctx)
            if refused is not None:
                runtime.trace(ctx.session_id).event("hook_denied", tool=canon, hook="mitigations", run_key=ctx.run_key,
                                                    error=refused[:300])
                result = ToolResult(_cap(refused, REPAIR_CHARS), is_error=True, error_class="permanent")
                return self._record(name, canon, args, ctx, result, start, attempts=attempts, denied=True)
        # 7. the cap; then the run's journal (agent/checkpoints.py) and the session's notes,
        # outside the conversation (agent/notes.py)
        result = ToolResult(_cap(json.dumps(data, default=str), MAX_CHARS), data=data, key=key)
        self._note_untrusted(canon, ctx, data)
        if writes:
            self._journal(canon, fixed, ctx, key, data)
            try:
                notes.after_call(ctx, canon, fixed, data)
            except Exception as exc:           # the notes never fail the call they record
                runtime.trace(ctx.session_id).event("notes_error", tool=canon, error=f"{type(exc).__name__}: {exc}"[:200])
        return self._record(name, canon, args, ctx, result, start, attempts=attempts)

    def _already_done(self, canon: str, fixed: dict, ctx: CallContext) -> "ToolResult | None":
        """The recorded result of a write whose approval would be asked, when the same write (its
        key) is already in this run's journal: the brief's resume, "skip a step whose key is among
        the completed calls, or reuse its recorded result". Before, a run resumed after /stop could
        make the write's call again, and the gate asked the operator a second time for a write that
        had run. Reached only after the stop check and the prohibitions, which raise before an ask."""
        if ctx.run_key is None:
            return None
        key = derive_key(canon, fixed, ctx)
        try:
            entry = importlib.import_module("agent.checkpoints").journal_of(ctx.run_key).get(key)
        except Exception:
            return None
        if entry is None:
            return None
        # what changed since the call that ran: a field the key leaves out, such as a reply's words
        ran = entry.get("args") or {}
        changed = sorted(k for k in fixed if json.dumps(fixed.get(k), sort_keys=True, default=str)
                         != json.dumps(ran.get(k), sort_keys=True, default=str))
        runtime.trace(ctx.session_id).event("journal_reused", tool=canon, run_key=ctx.run_key, key=key,
                                            action_class=ctx.action_class, changed=changed)
        data = entry["result"]
        if isinstance(data, dict):
            # said as the target says a repeat of a key ("already_sent", sandbox/notices.py), so neither the
            # model nor the turn's report reads a second send
            data = {**data, "status": "already_sent"} if data.get("status") == "sent" else dict(data)
            data["note"] = ("Already done earlier in this run, so nothing new ran and no approval was asked: "
                            "this is that call's result." + (f" What you sent now differs ({', '.join(changed)}) "
                                                             "and was not used." if changed else ""))
        return ToolResult(_cap(json.dumps(data, default=str), MAX_CHARS), data=data, key=key)

    def _note_untrusted(self, canon: str, ctx: CallContext, data) -> None:
        """Note each stranger's words a result carries (agent/provenance.py: from_result), for this
        run and on this call's ctx. The read has happened, so a store that cannot be written does not
        fail the call: the trace says so, and this registry keeps the record itself, so every later
        call of the run in this process still carries it."""
        for source, record_id in provenance.from_result(canon, data):
            entry = {"source": source, "id": record_id, "via": canon}
            try:
                provenance.note(ctx.session_id, _scope(ctx), source, record_id, via=canon)
            except Exception as exc:
                runtime.trace(ctx.session_id).event("provenance_error", tool=canon, run_key=ctx.run_key,
                                                    error=f"{type(exc).__name__}: {exc}"[:200])
                self._unnoted[_scope(ctx)] = _merged(self._unnoted.get(_scope(ctx)), [entry])
            if not any(e.get("source") == source and e.get("id") == record_id for e in ctx.untrusted):
                ctx.untrusted.append(entry)

    def _journal(self, canon: str, fixed: dict, ctx: CallContext, key: str, data) -> None:
        """Add a successful write to its run's journal, with the arguments that ran and the
        result, so a replay of the run can skip it and /rollback can undo it. Only a call with
        a run key has a run, and an operator's command on a run (/rollback's undo) is not one of
        its steps, so a second /rollback never undoes the undo. The write has already happened,
        so a journal that cannot be written does not fail the call: the key still makes a second
        try of the write a no-op at the target, and the trace says the entry is missing."""
        if ctx.run_key is None or ctx.origin == "operator_command":
            return
        try:
            with telemetry.step("state_write", store="journal", tool=canon, key=key, run_key=ctx.run_key):
                importlib.import_module("agent.checkpoints").record_completed(
                    ctx.run_key, key, tool=canon, args=fixed, result=json.loads(json.dumps(data, default=str)))
        except Exception as exc:
            runtime.trace(ctx.session_id).event("journal_error", tool=canon, run_key=ctx.run_key, key=key,
                                                error=f"{type(exc).__name__}: {exc}"[:200])

    def _run(self, canon: str, run, fixed: dict, ctx: CallContext, key: str | None):
        """Run the tool: on the MCP server (the app and run.py), or in this process for a
        test that replaces a sandbox function (transport="local"). Either way it returns the
        data or raises the error the tool raised, so the steps around it are the same."""
        if canon in impl.REGISTRY_TOOLS:
            from agent import codecalls
            return codecalls.run(fixed.get("program"), ctx, self, self._offered.get(_scope(ctx), []))
        if canon == "tools_search":
            fixed = {**fixed, "_offered": self._offered.get(_scope(ctx), [])}   # never seen by the model
        if self.transport == "local":
            return self._searched(canon, ctx, run(fixed, ctx, key))
        left = None if ctx.deadline is None else ctx.deadline - time.time()
        reply = mcp_client.shared().call(canon, fixed, self._context(ctx, key), timeout=left)
        self.served_release = reply.get("release_id")
        self._tool_state = reply.get("state") or {}
        trace = runtime.trace(ctx.session_id)
        for line in reply.get("trace") or []:
            kind = line.pop("type", "tool_event")
            trace.event(kind, **{k: v for k, v in line.items() if k not in ("at", "session_id", "run_id")})
        self.served_by = reply.get("pid")
        if reply["ok"]:
            _tell_script(canon, fixed, reply["data"])
            return self._searched(canon, ctx, reply["data"])
        error = reply["error"]
        if error["type"] == "transient":
            raise access.TransientError(error["message"])
        if error["type"] == "end_run":
            raise EndRun(error["message"], error["end_reason"])
        if error["type"] == "tool":
            exc = ToolError(error["message"])
            exc.error_class, exc.retryable = error.get("error_class") or "permanent", bool(error.get("retryable"))
            raise exc
        raise ValueError(error["message"])

    def _searched(self, canon: str, ctx: CallContext, data):
        """After a search, remember what it found for this run, and log it so misses can be counted."""
        if canon == "tools_search" and isinstance(data, dict):
            scope = _scope(ctx)
            names = [f["name"] for f in data.get("found") or []]
            known = self._found.setdefault(scope, [])
            known += [n for n in names if n not in known]
            runtime.trace(ctx.session_id).event("tool_search", query=data.get("query"), found=names,
                                                matched=bool(names), offered=len(self._offered.get(scope, [])),
                                                run_key=ctx.run_key)
        return data

    def _context(self, ctx: CallContext, key: str | None) -> dict:
        """Everything the call needs, carried with it: the server keeps nothing between calls."""
        run = runtime.current_run()
        return {
            "key": key,
            "ctx": asdict(ctx),
            "run": {"run_id": run.run_id, "arm": run.arm, "task_id": run.task_id, "sweep": run.sweep,
                    "backend": run.backend} if run else None,
            "session": runtime.current_session(),
            "paths": {STATE_ENV: str(state_dir()), RESULTS_ENV: str(results_dir()), TRACES_ENV: str(traces_dir())},
            "switches": runtime.switches(),
            "state": self._tool_state,
        }

    def _record(self, asked: str, canon: str | None, args: dict, ctx: CallContext, result: ToolResult,
                start: float, attempts: int = 0, rejected: bool = False, denied: bool = False,
                awaiting: str | None = None, reused: bool = False, timed_out: bool = False) -> ToolResult:
        """The call record (Lecture 3, slide 42), as the trace's tool_call line."""
        result.latency_s = time.monotonic() - start
        # the verdict, for the call's span: what stopped the call, that the journal's result was reused, or that it ran
        verdict = ("killed" if result.end_reason == KILLED else "awaiting_approval" if awaiting else "denied" if denied
                   else "rejected" if rejected else "protocol" if result.error_class == "protocol"
                   else "reused" if reused else "ran")
        self._verdicts[id(ctx)] = {"verdict": verdict, "attempts": attempts, "timed_out": timed_out}
        runtime.trace(ctx.session_id).tool_call(
            ctx.step, {"id": ctx.call_id or f"call_{uuid.uuid4().hex[:12]}", "name": canon or asked, "input": args},
            result, plan_step=ctx.plan_step, asked_as=asked, caller=ctx.caller, use_case=ctx.use_case,
            key=result.key, error_class=result.error_class, attempts=attempts, rejected=rejected, denied=denied,
            action_class=ctx.action_class, origin=ctx.origin, run_key=ctx.run_key, approved=ctx.approved,
            awaiting_approval=awaiting, transport=self.transport, server_pid=self.served_by,
            server_release=self.served_release, timed_out=timed_out or None, cost_usd=0.0, summary=result.content[:200])
        return result


def _timed_out(tool: str, exc: "mcp_client.CallTimeout", writes: bool) -> str:
    """What the model reads for a call that did not answer in its time (TIMED_OUT, NOT_RUN)."""
    if not exc.sent:
        why = "no time was left in this run to run it" if exc.capped else "no tool server was free in time"
        return NOT_RUN.format(tool=tool, why=why)
    effect = ("whether its change was made is not known; the operator can check" if writes
              else "so it gave no result")
    limit = "the time left in this run" if exc.capped else "time"
    return TIMED_OUT.format(tool=tool, limit=limit, secs=exc.timeout_s, effect=effect)


def _as_sent(definition: dict, canonical_name: str) -> dict:
    """A definition as the model receives it: its examples rendered into the description
    when examples.<tool> is on (Lecture 3, slide 18), and strict: true when strict.<tool>
    is on (slides 20 to 22). Every other field is sent as it is written."""
    sent = {k: v for k, v in definition.items() if k != "examples"}
    examples = definition.get("examples")
    if examples and runtime.switch(f"examples.{canonical_name}", "off") == "on":
        first, *rest = examples
        text = f" Example, a typical call: {json.dumps(first)}."
        text += "".join(f" The less usual case: {json.dumps(e)}." for e in rest)
        sent["description"] = definition["description"] + text
    if runtime.switch(f"strict.{canonical_name}", "off") == "on":
        sent["strict"] = True
        sent["input_schema"] = _strict_schema(definition["input_schema"])
    return sent


GROUP_FIELDS = ("group_id", "group_ids")    # the fields that take a group ID, one or a list


def _strict_schema(schema: dict, enums: bool = True) -> dict:
    """A schema fitted for strict mode (slide 21): every property required, each optional one
    nullable. With `enums`, a group field takes only the catalog's IDs (an enum read from the
    sandbox when the definitions are built), so the model cannot write an ID no group holds.
    The boundary checks a call against the same fitting without the enum, so its unknown-group
    error still names the closest groups."""
    properties, required = {}, set(schema.get("required") or [])
    groups = _catalog_ids() if enums and any(f in schema["properties"] for f in GROUP_FIELDS) else None
    for name, prop in schema["properties"].items():
        prop = json.loads(json.dumps(prop))
        if groups and name == "group_id":
            prop["enum"] = list(groups)
        elif groups and name == "group_ids":
            prop["items"] = {**prop.get("items", {}), "enum": list(groups)}
        if name not in required:
            kinds = prop.get("type", "string")
            prop["type"] = list(dict.fromkeys(([kinds] if isinstance(kinds, str) else kinds) + ["null"]))
            if "enum" in prop and None not in prop["enum"]:
                prop["enum"] = prop["enum"] + [None]
        properties[name] = prop
    return {**schema, "properties": properties, "required": list(schema["properties"]),
            "additionalProperties": False}


def _catalog_ids() -> list[str]:
    """Every group ID in the catalog, in ID order."""
    with db.connect() as conn:
        return [row["id"] for row in conn.execute("SELECT id FROM groups ORDER BY id")]


def _killed_result() -> ToolResult:
    return ToolResult(KILLED_TEXT, is_error=True, error_class="permanent", end_reason=KILLED)


def _switched_off(ctx: CallContext, tool: str) -> ToolResult | None:
    """Before a call and before each retry: the kill switch's result if the desk is switched off,
    a denial if the switch cannot be read (failing closed), or None to go on."""
    try:
        from agent import control
        return _killed_result() if control.killed() else None
    except Exception as exc:
        runtime.trace(ctx.session_id).event("hook_denied", tool=tool, hook="kill_switch", run_key=ctx.run_key,
                                            error=f"{type(exc).__name__}: {exc}"[:300])
        return ToolResult(DENIED, is_error=True, error_class="permanent")


def _merged(given: list[dict] | None, stored: list[dict]) -> list[dict]:
    """The records a caller put on the ctx, then the stored ones it did not, each once."""
    out = [dict(e) for e in given or []]
    seen = {(e.get("source"), e.get("id")) for e in out}
    return out + [e for e in stored if (e.get("source"), e.get("id")) not in seen]


def _scope(ctx: CallContext) -> str:
    """The run a call belongs to: its run key, or its session until callers set one."""
    return ctx.run_key or ctx.session_id


def _tell_script(tool: str, args: dict, data) -> None:
    """A send ran in the server's process, so tell this process's scripted strangers
    (run.py's channel script) that the agent wrote on the thread, as channel.send would."""
    if not isinstance(data, dict) or data.get("status") != "sent" or not args.get("thread_id"):
        return
    script = getattr(channel, "_script", None)
    if script is None or not script.people:
        return
    for message in channel.messages(str(args["thread_id"])):
        if message.id == data.get("message_id"):
            script.sent(message)


def _approvals():
    """Shruti Tewaney's agent/approvals.py, or None if it cannot be imported."""
    try:
        return importlib.import_module("agent.approvals")
    except ModuleNotFoundError as exc:
        if exc.name != "agent.approvals":
            raise
        return None


def _cap(text: str, limit: int) -> str:
    """At most `limit` characters, saying so when cut."""
    if len(text) <= limit:
        return text
    note = f" … [cut: showed {limit} of {len(text)} characters; narrow the query to see the rest]"
    return text[: limit - len(note)] + note


_registry: Registry | None = None


def get_registry() -> Registry:
    global _registry
    if _registry is None:
        _registry = Registry()
    return _registry
