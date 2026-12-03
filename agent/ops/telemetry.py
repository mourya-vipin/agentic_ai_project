"""Session-scoped spans (final submission, Part 3 task 1; contract F3.3).

Owner: Aman Panigrahi.

The spans are OpenTelemetry spans (opentelemetry-sdk, pinned in requirements.txt), named as
the GenAI conventions name them where a name exists. They are written as JSON lines, one span
a line, to:

    traces/<session_id>.spans.jsonl        a session of the app
    results/<arm>/<run_id>.spans.jsonl     a run.py run, beside its record and its trace

A run.py run needs no change to run.py: the run's trace already sits in the run's folder
(harness.runtime.current_run().trace.path), so its spans go beside it.

How to use it, in your own files:

    with telemetry.session_span(session_id, "console"):        # once per turn (agent/service.py)
        with telemetry.step("tool_call", name=call.name, args=call.input, run_key=ctx.run_key) as s:
            result = ...
            s.set(result=result.content, error=result.is_error)

    kind: plan | plan_revision | tool_call | state_read | state_write | model_call | terminal

Every span carries release_id, session_id and the run's run_key (a step with run_key= passes it
to the steps inside it). latency_ms is set when a step ends, unless the caller set it.
A value from untrusted input: step(..., untrusted=True, source="thread/<thread_id>").
A model call's context goes in by reference: step("model_call", context_ref="<trace file>:<line>").

Content is off by default. With it off, an identifier (an ID, a tool name, an enum value)
stays as it is, so an operator can still scope by record and by source; any other text in
args, result, content, prompt, reply or text is replaced by its SHA-256 (16 hex characters)
and its length, which match it to the development trace (harness/trace.py), which keeps
content in full. To capture content too, set OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true.

A step outside any session span writes nothing. A span that cannot be written never stops
the agent: the error is reported once on stderr.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from opentelemetry import context as otel_context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from harness import runtime
from harness.paths import traces_dir

KINDS = ("plan", "plan_revision", "tool_call", "state_read", "state_write", "model_call", "terminal")
CHANNELS = ("console", "outside")
SESSION_KIND = "session"
AGENT_NAME = "it-access-desk"
CONTENT_ENV = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"
CONTENT_KEYS = frozenset({"args", "result", "content", "prompt", "reply", "text"})
NO_RELEASE = "unreleased"           # until agent/ops/release.py is on main
SUFFIX = ".spans.jsonl"

# the span kind the GenAI conventions give each operation (Lecture 9, slide 24): a model call goes out to the
# provider, so CLIENT; our own steps, the session's turn and a tool our registry runs in process, are INTERNAL
SPAN_KINDS = {"model_call": SpanKind.CLIENT}
# gen_ai.provider.name, required on a chat span (Lecture 9, slide 25), from the backend the run uses
PROVIDERS = {"openai-compatible": "openai", "anthropic": "anthropic"}

_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:#/@-]{1,64}$")
# our names → the GenAI conventions' names, written as well as ours
_GENAI = {"name": "gen_ai.tool.name", "call_id": "gen_ai.tool.call.id", "model": "gen_ai.request.model",
          "tokens_in": "gen_ai.usage.input_tokens", "tokens_out": "gen_ai.usage.output_tokens"}


@dataclass
class _Session:
    session_id: str
    path: Path
    base: dict = field(default_factory=dict)


_session: contextvars.ContextVar[_Session | None] = contextvars.ContextVar("spans_session", default=None)
_run_key: contextvars.ContextVar[str | None] = contextvars.ContextVar("spans_run_key", default=None)


# -- where spans go -------------------------------------------------------------------------

def spans_path(session_id: str) -> Path:
    """The spans file of this session: beside the run's record in a run.py run, else traces/."""
    run = runtime.current_run()
    if run is not None:
        return run.trace.path.with_name(f"{run.run_id}{SUFFIX}")
    return traces_dir() / f"{runtime.safe_name(session_id)}{SUFFIX}"


def read(path: Path | str) -> list[dict]:
    """Every span in a spans file, in the order they ended (a step before the span it is in)."""
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def content_on() -> bool:
    """Whether spans carry content in full. Off unless the environment turns it on."""
    return os.environ.get(CONTENT_ENV, "").strip().lower() in ("1", "true", "yes", "on")


class _JsonLines(SpanExporter):
    """Writes each span, as it ends, to the spans file of the session it belongs to."""

    def __init__(self):
        self._routes: dict[int, Path] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._warned = False

    def route(self, trace_id: int, path: Path) -> None:
        with self._guard:
            self._routes[trace_id] = path

    def _lock(self, path: Path) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(str(path), threading.Lock())

    def export(self, spans) -> SpanExportResult:
        result = SpanExportResult.SUCCESS
        for span in spans:
            trace_id = span.context.trace_id
            with self._guard:
                path = self._routes.get(trace_id)
                if span.parent is None:          # the session span ends last: its route is done
                    self._routes.pop(trace_id, None)
            if path is None:
                continue
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                text = json.dumps(_line(span), default=str) + "\n"
                with self._lock(path), path.open("a", encoding="utf-8") as fh:
                    fh.write(text)
            except OSError as exc:
                result = SpanExportResult.FAILURE
                if not self._warned:
                    self._warned = True
                    print(f"agent.ops.telemetry: could not write spans to {path}: {exc}", file=sys.stderr)
        return result

    def shutdown(self) -> None:
        pass


def _iso(ns: int | None) -> str | None:
    if ns is None:
        return None
    return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).isoformat(timespec="milliseconds")


def _line(span: ReadableSpan) -> dict:
    duration = (span.end_time - span.start_time) / 1e6 if span.end_time and span.start_time else None
    return {
        "name": span.name,
        "trace_id": f"{span.context.trace_id:032x}",
        "span_id": f"{span.context.span_id:016x}",
        "parent_id": f"{span.parent.span_id:016x}" if span.parent else None,
        "start": _iso(span.start_time), "end": _iso(span.end_time),
        "duration_ms": round(duration, 3) if duration is not None else None,
        "status": span.status.status_code.name,
        "span_kind": span.kind.name,
        "attributes": dict(span.attributes or {}),
    }


_exporter = _JsonLines()
_provider = TracerProvider(resource=Resource.create({"service.name": AGENT_NAME}))
_provider.add_span_processor(SimpleSpanProcessor(_exporter))
_tracer = _provider.get_tracer("agent.ops.telemetry")   # our own provider: no global one is set


# -- attributes -------------------------------------------------------------------------------

def _digest(text: str) -> dict:
    return {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], "chars": len(text)}


def _flatten(key: str, value, out: dict, hide: bool) -> None:
    """One attribute as OpenTelemetry takes them: a dict becomes dotted keys, a list of plain
    values stays a list. With `hide`, text that is not an identifier becomes its digest."""
    if value is None:
        return
    if isinstance(value, bool) or isinstance(value, (int, float)):
        out[key] = value
    elif isinstance(value, str):
        if hide and not _IDENTIFIER.match(value):
            for k, v in _digest(value).items():
                out[f"{key}.{k}"] = v
        else:
            out[key] = value
    elif isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{key}.{k}", v, out, hide)
    elif isinstance(value, (list, tuple)):
        items = list(value)
        if all(isinstance(v, str) for v in items) and not (hide and not all(_IDENTIFIER.match(v) for v in items)):
            out[key] = items
        elif all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in items) and items:
            out[key] = items
        else:
            _flatten(key, json.dumps(items, default=str), out, hide)
    else:
        _flatten(key, str(value), out, hide)


def attributes(attrs: dict, *, content: bool | None = None) -> dict:
    """The span attributes for these values: flat, with content hidden unless it is on."""
    hide_content = not (content_on() if content is None else content)
    out: dict = {}
    for key, value in attrs.items():
        _flatten(key, value, out, hide_content and key in CONTENT_KEYS)
        if key in _GENAI and key in out:
            out[_GENAI[key]] = out[key]
    return out


class Step:
    """The handle a step yields: add what you learn after the call (its result, its error)."""

    def __init__(self, span: Span | None):
        self._span = span

    def set(self, **attrs) -> None:
        if self._span is not None and attrs:
            try:
                self._span.set_attributes(attributes(attrs))
            except Exception as exc:                  # a span never stops the agent
                print(f"agent.ops.telemetry: attribute not recorded: {exc}", file=sys.stderr)

    @property
    def recording(self) -> bool:
        return self._span is not None


# -- the two context managers -----------------------------------------------------------------

def _release_id() -> str:
    try:
        from agent.ops import release
    except ImportError:
        return NO_RELEASE
    return release.release_id()


@contextlib.contextmanager
def session_span(session_id: str, channel: str) -> Iterator[Step]:
    """One turn of a session, on the console or the outside channel: the span every step is in.
    The release identifier is read once, when it opens, and goes on every span inside it."""
    if channel not in CHANNELS:
        raise ValueError(f"channel is one of {CHANNELS}, not {channel!r}")
    run = runtime.current_run()
    base = {"session_id": session_id, "release_id": _release_id(), "channel": channel}
    if run is not None:
        base["run_id"] = run.run_id
    state = _Session(session_id, spans_path(session_id), base)
    span_attrs = {**base, "kind": SESSION_KIND, "gen_ai.operation.name": "invoke_agent",
                  "gen_ai.agent.name": AGENT_NAME, "gen_ai.conversation.id": session_id}
    # each session span is the root of its own trace, even if another one is open around it
    with _tracer.start_as_current_span(f"invoke_agent {AGENT_NAME}", context=otel_context.Context(),
                                       attributes=span_attrs, record_exception=False,
                                       set_status_on_exception=False) as span:
        _exporter.route(span.get_span_context().trace_id, state.path)
        token, key_token = _session.set(state), _run_key.set(None)
        try:
            yield Step(span)
        except BaseException as exc:
            _failed(span, exc)
            raise
        finally:
            _run_key.reset(key_token)
            _session.reset(token)


@contextlib.contextmanager
def step(kind: str, **attrs) -> Iterator[Step]:
    """One step of the session: a plan or its revision, a tool call, a state read or write, a
    model call, the terminal state. Outside a session span it records nothing."""
    if kind not in KINDS:
        raise ValueError(f"kind is one of {KINDS}, not {kind!r}")
    state = _session.get()
    if state is None:
        yield Step(None)
        return
    run_key = attrs.pop("run_key", None) or _run_key.get()
    base = {**state.base, "kind": kind, **({"run_key": run_key} if run_key else {})}
    name, extra = kind, {}
    if kind == "tool_call":
        name, extra = f"execute_tool {attrs.get('name') or ''}".strip(), {"gen_ai.operation.name": "execute_tool"}
    elif kind == "model_call":
        name, extra = f"chat {attrs.get('model') or ''}".strip(), {"gen_ai.operation.name": "chat",
                                                                   "gen_ai.provider.name": provider_name()}
    try:
        span_attrs = {**attributes(base, content=True), **extra, **attributes(attrs)}
    except Exception as exc:                          # a span never stops the agent
        print(f"agent.ops.telemetry: attributes not recorded: {exc}", file=sys.stderr)
        span_attrs = {**attributes(base, content=True), **extra}
    with _tracer.start_as_current_span(name, kind=SPAN_KINDS.get(kind, SpanKind.INTERNAL), attributes=span_attrs,
                                       record_exception=False, set_status_on_exception=False) as span:
        key_token = _run_key.set(run_key)
        try:
            yield Step(span)
        except BaseException as exc:
            _failed(span, exc)
            raise
        finally:
            _run_key.reset(key_token)
            if "latency_ms" not in (span.attributes or {}):
                start = getattr(span, "start_time", None)
                if start:
                    span.set_attribute("latency_ms", round((time.time_ns() - start) / 1e6, 3))


def provider_name() -> str:
    """gen_ai.provider.name for the run's backend: "openai" for settings.yaml's openai-compatible provider at
    OpenAI itself (base_url null), "anthropic" for Anthropic. Another endpoint, or a test's scripted backend,
    is named by the backend itself, as the conventions allow for a provider they do not list."""
    try:
        backend = runtime.backend_name() or ""
        run = runtime.current_run()
        settings = run.settings if run is not None else runtime._cfg().settings
        base_url = getattr(settings, "base_url", None)
    except Exception:                                 # a span never stops the agent
        return "unknown"
    if backend == "openai-compatible" and base_url:
        return "openai-compatible"
    return PROVIDERS.get(backend, backend or "unknown")


def _failed(span: Span, exc: BaseException) -> None:
    """An exception inside a span: its type only, since its message may hold content."""
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
    span.set_attribute("error", True)
    span.set_attribute("error.type", type(exc).__name__)

