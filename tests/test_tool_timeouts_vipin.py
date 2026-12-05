"""A tool that stops answering (game day round 2, findings 3, 4, 5 and the server's half of 15):
a call that hangs is sent once and times out, in no more than what is left of its run's wall
clock; it holds up only its own server, not another session's calls; the model is told it
timed out, not that the tool does not exist; each call's record names the release its server
had loaded; and two servers writing at once never get the same ID. Real child processes, the
hung tool from tests/slow_mcp_server.py; no tokens. Owner: Vipin Mourya."""

import os
import sys
import threading
import time

import channel
from agent import mcp_client
from agent.ops.release import release_id
from agent.registry import GENERIC_PROTOCOL, CallContext, Registry, _timed_out
from harness import runtime
from harness.trace import read_trace
from mcp_server import server
from sandbox import pending, seed
from tests import mitigations_off
from tests.support import ScratchTest

LEO, REQ = "SYN-EMP-0031", "SYN-REQ-0005"
CHECK = {"employee_id": LEO, "group_ids": ["SYN-GRP-FINREP-READ"]}
READ = {"employee_id": LEO, "email": None, "name": None}
SLOW = [sys.executable, "-m", "tests.slow_mcp_server"]


def ctx(deadline=None):
    return CallContext("s-slow", 1, "model", "nonstandard_request", request_id=REQ, run_key="s-slow#1",
                       deadline=deadline)


class ToolTimeoutTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        mitigations_off.configure()
        self.calls_file = self.tmp / "slow_calls.txt"
        self.calls_file.touch()
        os.environ["SLOW_CALLS_FILE"] = str(self.calls_file)     # ScratchTest puts os.environ back after
        os.environ["SLOW_S"] = "8"
        self.registry = Registry()
        self.pool = mcp_client.Pool(size=2, command=SLOW)
        self.saved, mcp_client._shared = mcp_client._shared, self.pool

    def tearDown(self):
        mcp_client._shared = self.saved
        self.pool.close()
        super().tearDown()

    def sent(self) -> int:
        return len(self.calls_file.read_text().splitlines())

    def lines(self, kind):
        return [x for x in read_trace(runtime.trace("s-slow").path) if x["type"] == kind]

    def context(self):
        return self.registry._context(ctx(), None)

    def test_a_call_that_hangs_is_sent_once_and_times_out_in_its_time(self):
        started = time.monotonic()
        with self.assertRaises(mcp_client.CallTimeout) as raised:
            self.pool.call("policy_check_access", CHECK, self.context(), timeout=1.5)
        self.assertLess(time.monotonic() - started, 7)          # its 1.5 s and a server's start, not 2 x 60 s
        self.assertTrue(raised.exception.capped)
        self.assertTrue(raised.exception.sent)
        time.sleep(0.5)
        self.assertEqual(self.sent(), 1)                        # never sent again

    def test_a_hung_call_holds_up_only_its_own_server(self):
        hung = threading.Thread(target=lambda: self.assertRaises(
            mcp_client.CallTimeout, self.pool.call, "policy_check_access", CHECK, self.context(), 6))
        hung.start()
        while self.sent() == 0:                                  # the slow call is running on its server
            time.sleep(0.05)
        started = time.monotonic()
        reply = self.pool.call("directory_get_employee", READ, self.context())   # another session's read
        took = time.monotonic() - started
        self.assertTrue(reply["ok"], reply)
        self.assertTrue(hung.is_alive())                         # answered while the other call still hangs
        self.assertLess(took, 5)
        hung.join()

    def test_after_a_timeout_the_next_call_runs_on_a_new_server(self):
        first = self.pool.call("directory_get_employee", READ, self.context())
        with self.assertRaises(mcp_client.CallTimeout):
            self.pool.call("policy_check_access", CHECK, self.context(), timeout=1.0)
        again = self.pool.call("directory_get_employee", READ, self.context())
        self.assertTrue(again["ok"], again)
        self.assertNotEqual(first["pid"], again["pid"])          # the hung server's child was stopped

    def test_the_registry_gives_a_call_what_is_left_of_the_run_and_says_it_timed_out(self):
        started = time.monotonic()
        result = self.registry.call("policy_check_access", CHECK, ctx(deadline=time.time() + 2.0))
        self.assertLess(time.monotonic() - started, 8)
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_class, "transient")        # not "protocol": the tool exists
        self.assertNotEqual(result.content, GENERIC_PROTOCOL)
        self.assertIn("did not answer in the time left in this run", result.content)
        self.assertIn("do not call it again in this run", result.content)
        self.assertNotIn("[cut", result.content)
        timeout, = self.lines("mcp_timeout")
        self.assertEqual((timeout["tool"], timeout["capped"], timeout["sent"]), ("policy_check_access", True, True))
        call, = self.lines("tool_call")
        self.assertTrue(call["timed_out"])
        self.assertEqual(call["attempts"], 1)
        time.sleep(0.5)
        self.assertEqual(self.sent(), 1)

    def test_a_write_that_timed_out_says_its_effect_is_not_known(self):
        message = _timed_out("access_grant", mcp_client.CallTimeout("x", 60.0, capped=False), writes=True)
        self.assertIn("whether its change was made is not known", message)
        self.assertIn("did not answer in time (60 s)", message)

    def test_with_no_time_left_the_call_is_not_sent(self):
        result = self.registry.call("policy_check_access", CHECK, ctx(deadline=time.time() - 1))
        self.assertTrue(result.is_error)
        self.assertIn("was not run: no time was left in this run", result.content)
        self.assertEqual(self.sent(), 0)

    def test_each_call_names_the_release_its_server_loaded(self):
        mcp_client._shared = self.saved                          # our own server, not the slow one
        self.registry.call("directory_get_employee", READ, ctx())
        call, = self.lines("tool_call")
        self.assertEqual(call["server_release"], release_id())
        out = server.execute("directory_get_employee", READ, self.context())
        self.assertEqual(out["release_id"], server.loaded_release())


class SameIdTest(ScratchTest):
    def setUp(self):
        super().setUp()
        with channel.seeding():
            seed.reset()
            seed.seed(None)

    def test_two_writers_at_once_never_get_the_same_pending_id(self):
        made, errors = [], []

        def propose(n):
            try:
                made.append(pending.create("proposed_change", request_id=REQ, employee_id=LEO, key=f"k-{n}",
                                           stamp="s-same", action="grant", group_id="SYN-GRP-FINREP-WRITE"))
            except Exception as exc:                             # noqa: BLE001 — the test reports it
                errors.append(repr(exc))

        workers = [threading.Thread(target=propose, args=(n,)) for n in range(12)]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(made), 12)
        self.assertEqual(len(set(made)), 12)
