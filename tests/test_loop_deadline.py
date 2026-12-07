"""Each tool call of a U4 turn gets only what is left of the turn's wall clock (game day round 2, finding 6: one hung
call ran a 120 s run to 249 s, as the bound was checked only before each step). The loop sets CallContext.deadline;
the registry caps the MCP call's timeout at it (Vipin Mourya, #223). Each model call of the turn gets the same as its
request timeout (the model-change arms: l24 s02 and t04 s10 each hung 600 s on one model call, and t04's 120 s turn ran
for 614 s). Owner: Aman Panigrahi. No tokens: the real SDK's test talks to a local socket that never answers."""

import os
import socket
import threading
import time
from types import SimpleNamespace
from unittest import mock

from agent import loop
from agent import registry as registry_module
from tests.aman_support import TaskRunTest
from tests.support import ScratchTest


class TheDeadline(TaskRunTest):
    def test_every_model_tool_call_carries_the_turns_deadline(self):
        seen = []
        real = registry_module.Registry.call

        def call(self, name, args, ctx):
            seen.append((ctx.caller, ctx.deadline, time.time()))
            return real(self, name, args, ctx)

        before = time.time()
        with mock.patch.object(registry_module.Registry, "call", call):
            self.run_on("launch/l12a_lands_then_timeout", "GrantsForGrace")
        model_calls = [(d, at) for caller, d, at in seen if caller == "model"]
        self.assertTrue(model_calls, "the scripted run made tool calls")
        bound = self.of("bound")[0]["wall_clock_s"]
        for deadline, at in model_calls:
            self.assertIsNotNone(deadline)
            self.assertGreater(deadline, at)                                  # still time left at the call
            self.assertLessEqual(deadline, before + bound + 5)                # no more than the turn's bound


class TheModelCall(TaskRunTest):
    def test_a_hung_model_call_ends_the_turn_wall_clock_within_its_bound(self):
        from tests import fakes
        seen = []
        real_init = fakes.HangsOnTheModelCall.__init__

        def init(self, settings=None):
            real_init(self, settings)
            self.client.seen = seen

        started = time.monotonic()
        with mock.patch.object(fakes.HangsOnTheModelCall, "__init__", init):
            self.run_on("launch/l12a_lands_then_timeout", "HangsOnTheModelCall")
        self.assertLess(time.monotonic() - started, 60)
        bound = self.of("bound")[0]["wall_clock_s"]
        (timed,) = self.of("model_timeout")
        self.assertTrue(0 < timed["timeout_s"] <= bound, timed)
        self.assertIn("wall_clock", [x["terminal_reason"] for x in self.of("end")])
        # one request went out with a timeout, and no SDK retry; the routing calls (no deadline) went as before
        self.assertEqual(len(seen), 1)
        self.assertTrue(0 < seen[0][0] <= bound and seen[0][1] == 0, seen)


class _Silent:
    """A local socket that takes connections and never answers."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port, self.accepted, self.conns = self.sock.getsockname()[1], 0, []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.accepted += 1
            self.conns.append(conn)

    def close(self):
        for c in self.conns:
            c.close()
        self.sock.close()


class TheRealClient(ScratchTest):
    """harness/backends.py's OpenAI backend with the real openai SDK, pointed at a socket that never answers."""

    def setUp(self):
        super().setUp()
        from harness.backends import OpenAICompatibleBackend
        from harness.client import ModelClient
        from harness.settings import Settings
        self.server = _Silent()
        self.addCleanup(self.server.close)
        env = mock.patch.dict(os.environ, {"SYNTHETIC_TEST_KEY": "sk-SYNTHETIC-not-a-key"})
        env.start()
        self.addCleanup(env.stop)
        settings = Settings(provider="openai-compatible", model="gpt-4.1-mini",
                            base_url=f"http://127.0.0.1:{self.server.port}/v1", api_key_env="SYNTHETIC_TEST_KEY",
                            max_tokens=50, effort=None, fallbacks=None, session_token_ceiling=10 ** 9, jobs=1)
        self.client = ModelClient(OpenAICompatibleBackend(settings), None)
        self.built = SimpleNamespace(system="You answer.", messages=[{"role": "user", "content": "Hello."}],
                                     tools=None, tokens=10)

    def test_the_call_gets_what_is_left_and_stops_in_it(self):
        started = time.monotonic()
        with self.assertRaises(loop.ModelTimeout) as caught:
            loop.model_call(self.client, self.built, session_id="s-timeout", purpose="test",
                            deadline=time.time() + 1.5)
        took = time.monotonic() - started
        self.assertLess(took, 10, "the vendor client's 600 s default did not apply")
        self.assertGreaterEqual(took, 1.0)
        self.assertLessEqual(caught.exception.timeout_s, 1.5)
        self.assertEqual(self.server.accepted, 1, "sent once, not again by the SDK")

    def test_with_no_time_left_the_call_is_not_sent(self):
        with self.assertRaises(loop.ModelTimeout) as caught:
            loop.model_call(self.client, self.built, session_id="s-timeout", purpose="test",
                            deadline=time.time() - 1)
        self.assertEqual((caught.exception.timeout_s, self.server.accepted), (0.0, 0))

    def test_a_call_with_no_deadline_keeps_the_clients_own_timeout(self):
        loop._timed(self.client)
        self.assertIsInstance(self.client.backend.client, loop._TimedClient)
        self.assertEqual(self.client.backend.client.timeout.read, 600)         # the SDK's own, as before
        loop._call_timeout.seconds = 2.0
        try:
            self.assertEqual(self.client.backend.client.timeout, 2.0)
        finally:
            loop._call_timeout.seconds = None
