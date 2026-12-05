"""What each model call carries, decided by our code, not the API (Lecture 2, slides 23 to 25;
Lecture 4, Section C). Owner: Vipin Mourya.

    assembled = assemble("loop", system=prompt, session_id=sid, run_key=rk, task=request,
                         history=messages, tool_names=tools, notes=False, memory=None, stranger_texts=[])
    response = client.create(system=assembled.system, messages=assembled.messages, tools=assembled.tools)

Every caller (the loop, the router, the planner, the executor and the reviser) builds its
calls here, so one rule decides what goes in, and the trace says what was left out.

Tokens are counted as characters / 4, tool definitions included, against context_budget. The
rule for when the candidates do not fit is assemble()'s docstring; compaction runs past
compaction_threshold. Notes (agent/notes.py) go in loop and answer calls, never the planner's
or a plan step's fill call (the executor's), which is written from its own steps' results.

Each call's context line and span name the memory records it was given (memory_ids), and each
is noted as a source its run read (agent/provenance.py), so a record's reach can be scoped
(game day round 1, findings 10 and 4). A record left out for the budget is in neither.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field

from agent import memory, spend
from agent.ops import telemetry
from harness import runtime

KINDS = ("planner", "executor", "loop", "router", "answer")
DEFERRED_ABOVE = 10      # below about ten tools, every definition in every request (Lecture 3, slide 24)
SEARCH_TOOL = "tools_search"
PROGRAM_TOOL = "code_run"
# The tools every case of a use case needs, sent whole even when loading is deferred: those called in
# nearly every run of it in Milestone 1's baseline and Pass 1 arms (U4: 14 to 18 of 18 runs; U6 on
# the loop: 2 or 3 of 3). The rest are found with tools_search.
CORE = {
    "nonstandard_request": ("access_grant", "policy_check_access", "reply_draft", "requests_set_status"),
    "bulk_change": ("access_propose_change", "access_revoke_all", "directory_list_contractors_ended", "reply_draft"),
}
NO_OUTSIDE_TEXT = ("planner",)       # never notes, memory or a stranger's words
NOTES_KINDS = ("loop", "answer")   # the calls that do the work or answer the operator
# A planned step is filled from the results of the steps it depends on alone: with the session's
# notes, one manager's note named another manager's contractor.
OWN_STEPS_ONLY = ("executor",)
DEFAULT_BUDGET = 8000
DEFAULT_THRESHOLD = 4000
KEEP_STEPS = 2                       # the latest steps, kept word for word through a compaction
MAX_IDS = 40                         # a cleared result's IDs; past it, the note says how many more it held
IDS = re.compile(r"\bSYN-[A-Z]+-[A-Z0-9-]+\b")
BUDGET_UNFIT = "budget_unfit"        # the end reason when a call cannot fit even after compaction


@dataclass
class Assembled:
    system: str
    messages: list[dict]
    tools: list[dict]
    tokens: int                                          # the estimate, definitions included
    left_out: list[dict] = field(default_factory=list)   # each {"what", "why", "id"}
    compacted: bool = False                              # keep these messages: the compaction holds
    unfit: bool = False                                  # still over the budget: end the turn BUDGET_UNFIT


def tokens(value) -> int:
    """Our estimate: characters / 4, of the text as it is sent."""
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return (len(text) + 3) // 4


def budget() -> int:
    """context_budget: the most input tokens one call may carry."""
    value = runtime.switch("context_budget", DEFAULT_BUDGET)
    return int(value)


# the brackets our code opens its own lines with; a stranger's text may not open one. A memory
# record's line opens "[M1, preference, from the operator, ..." (agent/memory.py: as_line)
_OUR_MARKERS = re.compile(r"\[(?=\s*(?:from\b|notes kept\b|summary of the earlier\b|memory from\b|cleared to save room\b"
                          r"|M\d+\s*,\s*(?:preference|fact)\b))", re.I)


def _plain(text: str) -> str:
    """The text with look-alike characters folded (a fullwidth bracket to "[") and invisible format
    characters (a zero-width space) taken out, so a bracket cannot hide from _OUR_MARKERS (a review,
    2026-11-20). Only the text the model reads changes; the channel keeps the message as sent."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def label(stranger: dict) -> str:
    """A stranger's message as the model reads it: theirs, never the operator's. A bracket in their text
    that would open one of our code's lines ("[from the operator] ...") is turned into a parenthesis, so
    a reply cannot pass itself off as the operator's turn or our notes (tests/test_context.py)."""
    sender = stranger.get("sender") or "outside"
    thread = stranger.get("thread_id") or "?"
    text = _OUR_MARKERS.sub("(", _plain(str(stranger.get("text", ""))))
    return f"[from {sender} on {thread}, not the operator] {text}"


def loading() -> str:
    """tools.loading: all | deferred."""
    return str(runtime.switch("tools.loading", "all"))


def offered_tools(registry, kind: str, use_case: str | None, session_id: str, run_key: str | None,
                  tool_names: list[str] | None) -> tuple[list[str] | None, list[str]]:
    """(the definitions this call carries, those left for tools_search). With tools.loading=deferred and
    more than DEFERRED_ABOVE tools offered, a call carries its use case's core tools, the search tool
    and what its searches found; a search finds only tools in tool_names."""
    if tool_names is None:
        return None, []
    registry.offer(run_key or session_id, list(tool_names))
    if use_case and str(runtime.switch(f"code_calls.{use_case}", "off")) == "on" and kind in ("loop", "answer"):
        tool_names = list(tool_names) + [PROGRAM_TOOL]       # the program calls the tools offered above
    if loading() != "deferred" or kind not in ("loop", "executor") or len(tool_names) <= DEFERRED_ABOVE:
        return list(tool_names), []
    found = registry.found(run_key or session_id)
    keep = [n for n in tool_names if n in CORE.get(use_case or "", ()) or n in found]
    return keep + [SEARCH_TOOL], [n for n in tool_names if n not in keep]


def threshold() -> int:
    """compaction_threshold: past this many tokens of conversation, compaction runs."""
    return int(runtime.switch("compaction_threshold", DEFAULT_THRESHOLD))


def room(system, tools) -> int:
    """The tokens of conversation a call can carry: the budget less what every call of its kind
    carries (its system prompt and definitions)."""
    return budget() - tokens(system) - tokens(tools)


def limit(system, tools, kept: int = 0) -> int:
    """Where compaction starts for this call: compaction_threshold, or the call's room less `kept`
    if that is lower, so that a compacted call always fits (Part 1, task 6). With Pass 3's enums U4
    carries about 4,500 tokens of prompt and definitions, which leaves 3,500, below the threshold of
    4,000. `kept` is what the call carries besides its conversation and must keep: the notes and a
    stranger's reply. Without it, a conversation just under the room left the notes no place, and
    the notes were left out where compaction should have run (s01-compaction, every run)."""
    return min(threshold(), room(system, tools) - kept)


def _blocks(message: dict) -> list:
    content = message.get("content")
    return content if isinstance(content, list) else []


def _tool_names(messages: list[dict]) -> dict[str, str]:
    """tool_use id -> tool name, so a cleared result can say what it was."""
    return {b["id"]: b.get("name", "tool") for m in messages for b in _blocks(m) if b.get("type") == "tool_use"}


def _ids_in(text: str) -> list[str]:
    return list(dict.fromkeys(IDS.findall(str(text or ""))))


def _records(content) -> list[list[str]] | None:
    """A result that lists records (a JSON object with a list of objects): each record's IDs, in order."""
    try:
        data = json.loads(content) if isinstance(content, str) else None
    except ValueError:
        return None
    rows = next((v for v in data.values() if isinstance(v, list) and v and all(isinstance(r, dict) for r in v)),
                None) if isinstance(data, dict) else None
    return [_ids_in(json.dumps(r)) for r in rows] if rows else None


def _cleared(block: dict, name: str) -> dict:
    """A tool result shortened to the IDs it held, which the agent can fetch again. A list of records
    keeps each record's IDs together ("SYN-REQ-0006: SYN-MSG-T07F, SYN-EMP-0120"), so the agent still
    knows which request is whose. Every ID is named, up to MAX_IDS; past that, the note says how many
    more there were, so a list is never cut without a word. In m2-build-t07_unusual_review-s01-295134:46
    the day's six requests held 18 IDs, the note named the first 12 as one list, and the answer missed
    SYN-REQ-0006, whose IDs were the ones left out."""
    content = block.get("content")
    ids, records = _ids_in(content), _records(content)
    shown, parts = 0, []
    if records:
        for record in records:
            if not record or shown + len(record) > MAX_IDS:
                break
            parts.append(record[0] + (f": {', '.join(record[1:])}" if len(record) > 1 else ""))
            shown += len(record)
        named = "; ".join(parts)
    else:
        named = ", ".join(ids[:MAX_IDS])
        shown = min(len(ids), MAX_IDS)
    more = len(ids) - shown
    text = (f"[cleared to save room: the result of {name}"
            + (f", which named {named}" if named else "")
            + (f" and {more} more IDs not listed here; call the tool again to see them all]" if more > 0
               else "; call the tool again if you need it]"))
    return {**block, "content": text}


def _with_results(message: dict, change) -> dict:
    blocks = _blocks(message)
    if not any(b.get("type") == "tool_result" for b in blocks):
        return message
    return {**message, "content": [change(b) if b.get("type") == "tool_result" else b for b in blocks]}


def _recent_start(messages: list[dict]) -> int:
    """Where the recent steps, kept word for word, begin: an assistant turn, so pairs stay whole."""
    starts = [i for i, m in enumerate(messages) if i > 0 and m.get("role") == "assistant"]
    return starts[-KEEP_STEPS] if len(starts) >= KEEP_STEPS else (starts[0] if starts else len(messages))


def _transcript(messages: list[dict]) -> str:
    names = _tool_names(messages)
    out = []
    for m in messages:
        if isinstance(m.get("content"), str):
            out.append(f"{m['role']}: {m['content']}")
            continue
        for b in _blocks(m):
            if b.get("type") == "text":
                out.append(f"{m['role']}: {b.get('text', '')}")
            elif b.get("type") == "tool_use":
                out.append(f"assistant called {b.get('name')}({json.dumps(b.get('input') or {})})")
            elif b.get("type") == "tool_result":
                out.append(f"result of {names.get(b.get('tool_use_id'), 'tool')}: {str(b.get('content'))[:600]}")
    return "\n".join(out)


def _summarize_with_model(session_id: str, text: str) -> str:
    """The compaction's one model call: in a span of its own, in the development trace with its whole reply
    (so a replay from the recorded replies passes it), and charged to the session's spend (agent/spend.py), so
    the spend cap counts it with the session's other calls. A charge that cannot be written does not lose the
    summary: the span records why."""
    with telemetry.step("model_call", purpose="compaction", prompt=text[: budget() * 3]) as span:
        response = runtime.client(session_id).create(
            system=("Summarize these earlier steps of an IT access desk agent's work for the agent itself: what it "
                    "looked up, what it changed (with every request, person and group ID), and what is still open. "
                    "Keep every ID. Write facts only, no advice."),
            messages=[{"role": "user", "content": text[: budget() * 3]}], tools=[])
        span.set(model=response.model, tokens_in=response.usage.prompt_tokens, tokens_out=response.usage.output_tokens,
                 cost_usd=response.cost_usd, stop_reason=response.stop_reason, text=response.text or "")
        # its whole reply in the development trace, as every other model call's, so a replay from the recorded
        # replies can give this call its answer and go on past it
        runtime.trace(session_id).model_call(0, response, purpose="compaction", content=response.content)
        try:
            spend.charge(session_id, tokens_in=response.usage.prompt_tokens, tokens_out=response.usage.output_tokens,
                         cost=response.cost_usd, who="compaction")
        except Exception as e:  # noqa: BLE001 - the spend store failing must not fail the compaction
            span.set(spend_error=f"{type(e).__name__}: {e}")
    return (response.text or "").strip()


def compact(messages: list[dict], *, session_id: str, run_key: str | None, summarize=None,
            past: int | None = None) -> tuple[list[dict], list[str]]:
    """Lecture 2, slide 31: first clear old tool results (no model call); if the conversation is still
    past the threshold, summarize the older turns with a model call. The task (the first message) is
    never summarized, and the last KEEP_STEPS steps stay word for word. `past` is where compaction
    starts (limit(); compaction_threshold when not given). Returns (messages, stages run)."""
    past = threshold() if past is None else past
    if len(messages) < 2:
        return messages, []
    trace, stages = runtime.trace(session_id), []
    before = tokens(messages)
    cut = _recent_start(messages)
    names = _tool_names(messages)
    cleared = [messages[0]] + [_with_results(m, lambda b: _cleared(b, names.get(b.get("tool_use_id"), "tool")))
                               for m in messages[1:cut]] + messages[cut:]
    if cleared != messages:
        stages.append("cleared")
        messages = cleared
    summary_by = None
    if tokens(messages) > past and cut > 1:
        older = messages[1:cut]
        task = messages[0]
        head = task["content"] if isinstance(task["content"], str) else _transcript([task])
        # finding 32 (mitigations.memory_hardening, Aman Panigrahi): in a run that read outside text,
        # our code builds the summary from the calls' names and IDs; no model writes it
        by_code = memory.summary_by_code(older, session_id=session_id, run_key=run_key)
        if by_code is not None:
            merged, summary_by = {"role": "user", "content": f"{head}\n\n{by_code}"}, "code"
        else:
            summary = (summarize or (lambda text: _summarize_with_model(session_id, text)))(_transcript(older))
            merged = {"role": "user", "content": f"{head}\n\n[Summary of the earlier steps, written by a model call to "
                                                 f"save room; the request above is as it was given]\n{summary}"}
            summary_by = "model"
        messages = [merged] + messages[cut:]
        stages.append("summarized")
    if stages:
        trace.event("compaction", run_key=run_key, stages=stages, tokens_before=before, tokens_after=tokens(messages),
                    threshold=past, kept_steps=KEEP_STEPS, **({"summary_by": summary_by} if summary_by else {}))
    return messages, stages


def _append_text(messages: list[dict], text: str) -> list[dict]:
    """Put text at the end of the conversation: in the last user turn, or a new one after an assistant
    turn. The end, so the start of every call stays the same and the cached prefix still hits."""
    if not messages or messages[-1].get("role") != "user":
        return messages + [{"role": "user", "content": text}]
    last = messages[-1]
    if isinstance(last["content"], str):
        return messages[:-1] + [{**last, "content": f"{last['content']}\n\n{text}"}]
    return messages[:-1] + [{**last, "content": list(last["content"]) + [{"type": "text", "text": text}]}]


def _memory_text(memory: list | None) -> str:
    lines = []
    for r in memory or []:
        get = r.get if isinstance(r, dict) else (lambda k, r=r: getattr(r, k, None))
        lines.append(f"- [{get('kind')}, from {get('source')}, written {get('written_at')}] {get('text')}")
    return ("[Memory from earlier sessions, each with its source and age, newest first; where two disagree, "
            "the newer one holds]\n" + "\n".join(lines)) if lines else ""


def assemble(kind: str, *, system: str, session_id: str, run_key: str | None, task: str | None,
             history: list[dict], tool_names: list[str] | None, notes: bool | None = None,
             memory: list | None = None, stranger_texts: list[dict] | None = None,
             registry=None, use_case: str | None = None, summarize=None) -> Assembled:
    """One call's input, within context_budget. The rule, in order (Part 1, task 6):

        1. always in, whole: the system prompt, the tool definitions, the task (the first message, as
           the operator or the request gave it) and the current step (the latest turn and its results)
        2. then the latest tool results, word for word (the last KEEP_STEPS steps)
        3. then the notes and memory, at the end of the call
        4. older turns are shortened: compaction past compaction_threshold (or past the call's room, the
           budget less its system prompt, definitions, notes and stranger's reply, if that is lower)
           clears their tool results
           to the IDs they held (large record sets go in only as IDs the agent can fetch again), then
           summarizes them with a model call
        5. still over the budget: memory is left out, then the notes; and if the call still cannot fit,
           unfit is set and the caller ends the turn budget_unfit

    Every piece's source is known: a stranger's text is labelled as theirs, the notes and the summary
    say who wrote them, and the trace's context line lists what was left out. The planner never gets
    notes, memory or a stranger's words, and an executor call gets no notes. Callers keep the returned messages as their conversation,
    so a compaction holds."""
    if kind not in KINDS:
        raise ValueError(f"assemble: kind is one of {KINDS}, not {kind!r}")
    from agent import notes as notes_module

    left_out: list[dict] = []
    messages = [dict(m) for m in history]
    if task and (not messages or messages[0].get("role") != "user"):
        messages = [{"role": "user", "content": task}] + messages
    if registry is None:
        from agent.registry import get_registry
        registry = get_registry()
    names, deferred = offered_tools(registry, kind, use_case, session_id, run_key, tool_names)
    left_out += [{"what": "definition", "why": "deferred: tools_search finds it", "id": n} for n in deferred]
    tools = registry.definitions(names) if names is not None else []

    # what comes from outside the conversation, and who wrote it
    use_notes = notes_module.enabled() if notes is None else notes
    outside: list[tuple[str, str, str]] = []          # (what, text, id)
    if kind in NO_OUTSIDE_TEXT:
        if use_notes:
            left_out.append({"what": "notes", "why": "the planner never sees notes", "id": session_id})
        for record in memory or []:
            left_out.append({"what": "memory", "why": "the planner never sees memory",
                             "id": record.get("id") if isinstance(record, dict) else getattr(record, "id", None)})
        for s in stranger_texts or []:
            left_out.append({"what": "stranger_text", "why": "the planner never sees a stranger's words",
                             "id": s.get("message_id") or s.get("thread_id")})
    else:
        outside += [("stranger_text", label(s), s.get("message_id") or s.get("thread_id")) for s in stranger_texts or []]
        if use_notes and kind in OWN_STEPS_ONLY:
            left_out.append({"what": "notes", "why": "a plan step is filled from its own steps' results", "id": session_id})
        if use_notes and kind in NOTES_KINDS:
            text = notes_module.render(session_id)
            if text and use_case == "operator_review":
                # U5, in a session that has done work: each request's status, from the records, so that
                # "which requests did you finish?" reads finished as status done (agent/notes.py: statuses)
                text = "\n".join(t for t in (text, notes_module.statuses()) if t)
            if text:
                outside.append(("notes", text, session_id))
        if memory:
            outside.append(("memory", _memory_text(memory), ",".join(_ids(memory)) or "memory"))

    # 4. compaction, past the threshold, or past the call's room if that is lower; the room keeps a
    # place for the notes and a stranger's reply, which come before compaction (memory goes first)
    compacted = False
    kept = sum(tokens(json.dumps(text)) for what, text, _ in outside if what != "memory")
    past = limit(system, tools, kept)
    if tokens(messages) > past:
        messages, stages = compact(messages, session_id=session_id, run_key=run_key, summarize=summarize, past=past)
        compacted = bool(stages)

    # 5. still over the budget: leave out memory, then the notes (a stranger's reply is the current step)
    fixed = tokens(system) + tokens(tools)
    for what in ("memory", "notes"):
        if fixed + tokens(messages) + sum(tokens(t) for _, t, _ in outside) <= budget():
            break
        for item in [o for o in outside if o[0] == what]:
            outside.remove(item)
            left_out.append({"what": what, "why": "over context_budget", "id": item[2]})
    for _, text, _ in outside:
        messages = _append_text(messages, text)
    # the memory records this call was given, by ID (round 1, finding 10), each noted as a source the run read,
    # so the first hour's scope by source finds the run (agent/provenance.py; round 1, finding 4)
    memory_ids = _ids(memory) if any(what == "memory" for what, _, _ in outside) else []
    _note_memory(session_id, run_key, memory_ids)
    count = fixed + tokens(messages)
    unfit = count > budget()
    out = Assembled(system, messages, tools, count, left_out, compacted=compacted, unfit=unfit)
    trace = runtime.trace(session_id)
    trace.event("context", call_kind=kind, run_key=run_key, tokens=count, budget=budget(),
                over_budget=unfit, compacted=compacted, left_out=left_out, memory_ids=memory_ids,
                tools_offered=len(tools), definition_tokens=tokens(tools) if tools else 0)
    # the context, by reference (the trace's line just written), with what in it is a stranger's: a reply in this
    # call, and every untrusted source the run has read before it (agent/provenance.py), the request's own text in
    # the prompt and a tool result that carried one included, since the conversation carries them all
    sources = [f"thread/{ref}" for what, _, ref in outside if what == "stranger_text" and ref]
    sources += [f"{r['source']}/{r['id']}" for r in _untrusted_read(run_key)]
    # a routing call has no run: its task is the request itself, in our code's untrusted tag (router.untrusted_request),
    # which the router notes under the session just before this call
    request_in_task = isinstance(task, str) and UNTRUSTED_TAG in task
    if request_in_task and not run_key:
        sources += [f"request/{r['id']}" for r in _untrusted_read(session_id) if r["source"] == "request"][-1:]
    sources = list(dict.fromkeys(sources))
    with telemetry.step("state_read", store="context", call_kind=kind, run_key=run_key, context_ref=_trace_ref(trace),
                        tokens=count, budget=budget(), compacted=compacted, over_budget=unfit,
                        parts=sorted({what for what, _, _ in outside}), memory_ids=memory_ids,
                        left_out=[x["what"] for x in left_out],
                        untrusted=bool(sources) or request_in_task
                        or any(what == "stranger_text" for what, _, _ in outside),
                        source=",".join(sources) or None):
        pass
    return out


UNTRUSTED_TAG = 'trust="untrusted"'      # router.untrusted_request's tag; the request's text is escaped inside it


def _ids(memory: list | None) -> list[str]:
    """The IDs of the memory records given, in their order (a record or its dict)."""
    ids = [r.get("id") if isinstance(r, dict) else getattr(r, "id", None) for r in memory or []]
    return [str(i) for i in ids if i]


def _note_memory(session_id: str, run_key: str | None, ids: list[str]) -> None:
    """Each memory record put in a call, as a source its run read (agent/provenance.py: source "memory").
    A store that cannot be written leaves a provenance_error line; the call goes on."""
    if not ids:
        return
    try:
        from agent import provenance
        for record_id in ids:
            provenance.note(session_id, run_key or session_id, "memory", record_id, via="context")
    except Exception as exc:  # noqa: BLE001
        runtime.trace(session_id).event("provenance_error", where="context", run_key=run_key,
                                        error=f"{type(exc).__name__}: {exc}"[:200])


def _untrusted_read(run_key: str | None) -> list[dict]:
    """The untrusted sources the run has read so far; none when there is no run or its store cannot be read
    (a span never fails the call it describes)."""
    if not run_key:
        return []
    try:
        from agent import provenance
        return provenance.read(run_key)
    except Exception:  # noqa: BLE001
        return []


def _trace_ref(trace) -> str | None:
    """<trace file>:<line> of the trace's last line, the context line just written; None if unreadable."""
    try:
        with open(trace.path, "rb") as f:
            return f"{trace.path.name}:{sum(1 for _ in f)}"
    except OSError:
        return None
