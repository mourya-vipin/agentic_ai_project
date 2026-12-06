"""The registry's client to our MCP server (mcp_server/server.py). Owner: Vipin Mourya.

    reply = mcp_client.shared().call("access_grant", args, context)              # {"ok", "data" | "error", ...}
    reply = mcp_client.shared().call("access_grant", args, context, timeout=12)  # at most 12 s, then CallTimeout

The registry starts the server itself, as a child process over stdio, the first time a
tool runs, so `make app` and run.py need nothing more. Each connection lives on a
background thread with its own event loop, so the registry's synchronous callers (the
loop, the workflows, the executor, the app's threads) can all use it. The connection
adopts the 2026-07-28 revision directly: no initialize, no session, nothing kept on
either side that a call needs; each call carries its context in _meta.

A server runs one call at a time (a call sets that process's run scope while it runs), so
the shared client is a small pool of servers (`Pool`, up to MAX_SERVERS): a call takes an
idle one, or starts one more, and gives it back after. One call that hangs holds one server
only; the other sessions' calls go on through the others (game day round 2, finding 4).
run.py makes one call at a time, so it uses one server, as before.

If the child dies, the next call starts a new one and is sent again once. That is safe
for writes because every write carries its key, and the sandbox accepts each key once.
A call that does not answer in its time is never sent again (round 2, finding 5): it
raises CallTimeout, and that server is closed (its child is stopped) and replaced, so
nothing waits behind the hung call. Its time is CALL_TIMEOUT_S, or less when the caller
gives less (the registry passes what is left of the run's wall clock).
"""

from __future__ import annotations

import asyncio
import atexit
import concurrent.futures
import os
import sys
import threading
import time
from concurrent.futures import Future

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from harness import ROOT

CALL_TIMEOUT_S = 60.0
START_TIMEOUT_S = 30.0
MAX_SERVERS = 4           # servers the shared pool may run at once: calls in flight at the same time


class ServerError(Exception):
    """The server could not run the call: an unknown tool, a broken process, or a failure the
    tool did not report. The registry treats it as a protocol error (Lecture 3, slide 34)."""


class CallTimeout(ServerError):
    """The call did not answer in its time. It was sent once and is not sent again; whether a
    write took effect is not known (its key makes a later retry safe). `capped` is True when
    the caller's time, not CALL_TIMEOUT_S, set the limit; `sent` is False when no server was
    free in time and the call never reached one."""

    def __init__(self, message: str, timeout_s: float, capped: bool, sent: bool = True):
        super().__init__(message)
        self.timeout_s, self.capped, self.sent = timeout_s, capped, sent


def call_time(timeout: float | None) -> tuple[float, bool]:
    """The time a call gets: CALL_TIMEOUT_S, or the caller's, if that is less. And whether the caller's set it."""
    if timeout is None or timeout >= CALL_TIMEOUT_S:
        return CALL_TIMEOUT_S, False
    return max(0.0, float(timeout)), True


class McpServer:
    def __init__(self, command: list[str] | None = None):
        self._command = command or [sys.executable, "-m", "mcp_server.server"]
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._client: Client | None = None
        self._closed: asyncio.Event | None = None
        self._done: Future | None = None
        self.revision: str | None = None
        self.starts = 0

    # -- the connection ---------------------------------------------------------------------

    def _ensure(self) -> None:
        with self._lock:
            if self._client is not None and self._done is not None and not self._done.done():
                return
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._loop.run_forever, name="mcp-client", daemon=True).start()
            ready: Future = Future()
            self._done = asyncio.run_coroutine_threadsafe(self._serve(ready), self._loop)
            try:
                ready.result(timeout=START_TIMEOUT_S)
            except Exception as exc:
                raise ServerError(f"the MCP server did not start: {type(exc).__name__}: {exc}") from exc
            self.starts += 1

    async def _serve(self, ready: Future) -> None:
        """Owns one connection for its whole life, so it opens and closes in one task."""
        from mcp_server.server import REVISION

        params = StdioServerParameters(command=self._command[0], args=self._command[1:], cwd=str(ROOT),
                                       env={**os.environ, "PYTHONPATH": str(ROOT)})
        closed = self._closed = asyncio.Event()
        client = None
        try:
            async with Client(params, mode=REVISION) as client:
                await client.list_tools()           # the 2026-07-28 client checks calls against the listing
                self._client, self.revision = client, client.protocol_version
                ready.set_result(True)
                await closed.wait()
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
            raise
        finally:
            if self._client is client:              # not a newer connection, started after this one was dropped
                self._client = None

    def close(self) -> None:
        with self._lock:
            if self._loop is not None and self._closed is not None:
                self._loop.call_soon_threadsafe(self._closed.set)
                if self._done is not None:
                    try:
                        self._done.result(timeout=5)
                    except Exception:
                        pass
            self._client = None

    def _drop(self) -> None:
        """After a call that hung: stop this connection's child without waiting for it, so the
        caller goes on at once, and let the next call start a new one."""
        with self._lock:
            if self._loop is not None and self._closed is not None:
                self._loop.call_soon_threadsafe(self._closed.set)
            self._client, self._done = None, None

    def _run(self, coro_fn, timeout_s: float = CALL_TIMEOUT_S, capped: bool = False):
        if timeout_s <= 0:                            # no time left: the call is not sent at all
            raise CallTimeout("no time left to send it", 0.0, capped, sent=False)
        self._ensure()
        future = asyncio.run_coroutine_threadsafe(coro_fn(self._client), self._loop)
        try:
            return future.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError:
            future.cancel()
            self._drop()
            raise CallTimeout(f"no answer in {timeout_s:.1f}s", timeout_s, capped) from None

    # -- what the registry calls ------------------------------------------------------------------

    def list_tools(self) -> list[dict]:
        """tools/list, as the server returns it."""
        async def go(client):
            return await client.list_tools()
        result = self._call_with_restart(go)
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in result.tools]

    def call(self, name: str, arguments: dict, context: dict, timeout: float | None = None) -> dict:
        """tools/call with the call's context in _meta. Returns the server's structured result.
        Raises CallTimeout if it does not answer in `timeout` seconds (at most CALL_TIMEOUT_S)."""
        return self._call(name, arguments, context, *call_time(timeout))

    def _call(self, name: str, arguments: dict, context: dict, timeout_s: float, capped: bool) -> dict:
        from mcp_server.server import CONTEXT_KEY

        async def go(client):
            return await client.call_tool(name, arguments, meta={CONTEXT_KEY: context})
        result = self._call_with_restart(go, timeout_s, capped)
        if not isinstance(result.structured_content, dict) or "ok" not in result.structured_content:
            raise ServerError(f"{name}: the server's result had no structured content")
        return result.structured_content

    def _call_with_restart(self, go, timeout_s: float = CALL_TIMEOUT_S, capped: bool = False):
        started = time.monotonic()
        for attempt in (1, 2):
            left = timeout_s - (time.monotonic() - started)
            try:
                return self._run(go, max(0.0, left), capped)
            except ServerError:                       # CallTimeout among them: a hung call is never sent again
                raise
            except Exception as exc:
                if _is_protocol_error(exc):
                    raise ServerError(f"{type(exc).__name__}: {exc}") from exc
                if attempt == 2:
                    raise ServerError(f"the MCP server failed twice: {type(exc).__name__}: {exc}") from exc
                self.close()                  # a broken connection: start a new server, send once more


def _is_protocol_error(exc: Exception) -> bool:
    """A JSON-RPC error the server sent (an unknown tool, a failure the tool did not report),
    not a connection that broke: that one starts a new server instead."""
    import mcp_types
    from mcp.shared.exceptions import MCPError
    return isinstance(exc, MCPError) and getattr(exc, "code", None) != mcp_types.CONNECTION_CLOSED


class Pool:
    """Up to `size` servers, each running one call at a time. The same calls as McpServer."""

    def __init__(self, size: int = MAX_SERVERS, command: list[str] | None = None):
        self.size, self._command = size, command
        self._idle: list[McpServer] = []
        self._servers: list[McpServer] = []
        self._free = threading.Condition()

    @property
    def revision(self) -> str | None:
        return next((s.revision for s in self._servers if s.revision), None)

    @property
    def starts(self) -> int:
        return sum(s.starts for s in self._servers)

    def _take(self, timeout_s: float, capped: bool) -> McpServer:
        until = time.monotonic() + timeout_s
        with self._free:
            while True:
                if self._idle:
                    return self._idle.pop()
                if len(self._servers) < self.size:
                    server = McpServer(self._command)
                    self._servers.append(server)
                    return server
                left = until - time.monotonic()
                if left <= 0:
                    raise CallTimeout(f"no server free in {timeout_s:.1f}s", timeout_s, capped, sent=False)
                self._free.wait(left)

    def _give_back(self, server: McpServer) -> None:
        with self._free:
            self._idle.append(server)
            self._free.notify()

    def call(self, name: str, arguments: dict, context: dict, timeout: float | None = None) -> dict:
        timeout_s, capped = call_time(timeout)
        started = time.monotonic()
        server = self._take(timeout_s, capped)
        try:
            # the time spent waiting for a free server counts against the call's own
            return server._call(name, arguments, context, max(0.0, timeout_s - (time.monotonic() - started)), capped)
        finally:
            self._give_back(server)       # after a timeout its child is already stopped; it starts a new one

    def list_tools(self) -> list[dict]:
        server = self._take(CALL_TIMEOUT_S, False)
        try:
            return server.list_tools()
        finally:
            self._give_back(server)

    def close(self) -> None:
        """Stop every server's child; the next call starts a new one."""
        with self._free:
            servers = list(self._servers)
        for server in servers:
            server.close()


_shared: Pool | None = None
_shared_lock = threading.Lock()


def shared() -> Pool:
    """This process's servers, started on first use."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Pool()
            atexit.register(_shared.close)
        return _shared
