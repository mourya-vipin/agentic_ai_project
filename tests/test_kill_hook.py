"""The kill switch's side in the hook and the registry (Part 3, task 5): with the desk switched off,
every call of every run is refused before anything else, the run ends with end reason "killed",
and nothing retries the call: not the registry's retry of a transient failure, not a program in
code_run, not the loop. The switch itself (agent/control.py) is Shruti Tewaney's and is tested in
tests/test_kill_switch.py. No tokens. Owner: Vipin Mourya."""

import uuid
from unittest import mock

import channel
from agent import control, executor, loop
from agent import registry as reg
from agent.bounds import Bound
from agent.registry import CallContext, Registry
from agent.router import NONSTANDARD, OPERATOR_REVIEW, TOOLS
from harness import runtime
from harness.trace import read_trace
from policy import hook
from policy.hook import Denied, policy_hook
from sandbox import access, db, seed
from tests import fakes
from tests.support import ScratchTest, fixed_run

SID, LEO, REQ = "s-kill", "SYN-EMP-0031", "SYN-REQ-0005"
GRANT = {"employee_id": LEO, "group_id": "SYN-GRP-FINREP-READ", "request_id": REQ}
LOOKUP = {"employee_id": LEO, "email": None, "name": None}     # strict: every field given
TASK = {"id": "t_kill_hook", "operator": ["Please handle the new access requests."], "outside": [],
        "check": "checks/example.py",
        "input": {"kind": "fact", "table": "employees", "id": "SYN-EMP-0164", "set": {"end_date": "2026-10-28"}}}


def ctx(run_no=1, origin="agent", use_case=NONSTANDARD):
    return CallContext(SID, 1, "model", use_case, request_id=REQ, run_key=control.run_key(SID, run_no),
                       origin=origin)


class KillHookTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        runtime.configure()
        self.registry = Registry()
        self.slept = self.enterContext(mock.patch.object(reg.time, "sleep"))    # the backoff, without waiting

    def lines(self, kind):
        return [x for x in read_trace(runtime.trace(SID).path) if x["type"] == kind]

    def holds(self, group):
        return group in {m["group_id"] for m in access.memberships(LEO)}

    def assertKilled(self, result):
        self.assertEqual((result.is_error, result.error_class, result.end_reason, result.content),
                         (True, "permanent", "killed", "The desk is switched off by the operator."))

    # -- the hook ----------------------------------------------------------------------------

    def test_the_hook_asks_the_switch_first_before_the_stop(self):
        control.stop(SID, 1)
        control.kill("operator", "drill")
        with self.assertRaises(Denied) as raised:
            policy_hook("access_grant", GRANT, ctx())
        self.assertEqual(raised.exception.reason, hook.KILLED)
        self.assertIsNone(raised.exception.action_class)       # refused before it is classified

    def test_it_refuses_the_operators_own_command_and_a_call_with_no_run(self):
        control.kill("operator", "drill")
        for c in (ctx(origin="operator_command"), CallContext(SID, 1, "workflow", NONSTANDARD)):
            with self.assertRaises(Denied):
                policy_hook("directory_get_employee", LOOKUP, c)

    def test_the_desk_on_changes_nothing_in_the_hook(self):
        policy_hook("directory_get_employee", LOOKUP, ctx())   # no exception

    # -- the registry ------------------------------------------------------------------------

    def test_a_write_with_the_desk_off_does_not_run_and_ends_the_run_killed(self):
        control.kill("operator", "drill")
        result = self.registry.call("access_grant", GRANT, ctx())
        self.assertKilled(result)
        self.assertFalse(self.holds("SYN-GRP-FINREP-READ"))
        line = self.lines("tool_call")[-1]
        self.assertEqual((line["name"], line["denied"]), ("access_grant", True))

    def test_every_run_is_refused_not_only_one(self):
        control.kill("operator", "drill")
        for run_no in (1, 2):
            self.assertKilled(self.registry.call("directory_get_employee", LOOKUP, ctx(run_no)))

    def test_a_call_the_boundary_would_reject_still_ends_the_run_killed(self):
        control.kill("operator", "drill")
        self.assertKilled(self.registry.call("access_grant", {}, ctx()))
        self.assertKilled(self.registry.call("teleport_user", {}, ctx()))
        self.assertEqual(self.lines("protocol_error"), [])

    def test_after_revive_calls_run_again(self):
        control.kill("operator", "drill")
        control.revive("operator")
        result = self.registry.call("directory_get_employee", LOOKUP, ctx())
        self.assertFalse(result.is_error, result.content)
        self.assertIsNone(result.end_reason)

    def test_a_pull_during_a_transient_retry_stops_the_retry(self):
        access.set_fault("access_grant", 2)                    # two tries fail; the third would land
        self.slept.side_effect = lambda s: control.kill("operator", "drill")
        result = self.registry.call("access_grant", GRANT, ctx())
        self.assertKilled(result)
        self.assertIsNotNone(result.key)                       # the write's key stays on the record
        self.assertEqual(self.lines("tool_call")[-1]["attempts"], 1)
        self.assertEqual(self.slept.call_count, 1)
        self.assertFalse(self.holds("SYN-GRP-FINREP-READ"))

    def test_a_switch_that_cannot_be_read_denies_the_call(self):
        with mock.patch.object(control, "killed", side_effect=OSError("disk gone")):
            result = self.registry.call("access_grant", GRANT, ctx())
        self.assertEqual((result.is_error, result.content, result.end_reason), (True, reg.DENIED, None))
        self.assertFalse(self.holds("SYN-GRP-FINREP-READ"))
        self.assertEqual(self.lines("hook_denied")[-1]["hook"], "kill_switch")

    # -- a program in code_run ---------------------------------------------------------------

    def test_a_program_goes_no_further_once_a_call_meets_the_switch(self):
        runtime.configure(overrides=["code_calls.operator_review=on"])
        self.addCleanup(runtime.configure)
        c = ctx(use_case=OPERATOR_REVIEW)
        self.registry.offer(reg._scope(c), TOOLS[OPERATOR_REVIEW])
        real = self.registry.call

        def pull_on_first_inner(name, args, inner):
            if inner.origin == "program" and not control.killed():
                control.kill("operator", "drill")              # pulled while the program runs
            return real(name, args, inner)
        self.registry.call = pull_on_first_inner
        result = real("code_run", {"program": 'call("requests_list_today")\n'
                                              'call("directory_get_employee", employee_id="SYN-EMP-0031")\n'
                                              'result = "both"'}, c)
        self.assertKilled(result)
        inner = [x["name"] for x in self.lines("tool_call") if x.get("origin") == "program"]
        self.assertEqual(inner, ["requests_list_today"])       # the second call never came
        self.assertEqual(self.lines("program")[-1]["status"], "killed")


class KilledRunTest(ScratchTest):
    """A whole run with the desk switched off, on a fake model: one refused call, then the end."""

    def setUp(self):
        super().setUp()
        runtime.configure()

    def test_the_loop_ends_killed_at_its_first_call_and_does_not_call_again(self):
        run_id = f"kill-{uuid.uuid4().hex[:8]}"
        with fixed_run(TASK, run_id, backend="never-stops") as run:     # it calls a tool on every step
            control.kill("operator", "drill")
            out = loop.run_loop(run_id, use_case=NONSTANDARD, system="You handle requests.", user_content="Go.",
                                tools=TOOLS[NONSTANDARD], bound=Bound(), run_key=control.run_key(run_id, 1))
            lines = read_trace(run.trace_path)
        self.assertEqual(out.end_reason, "killed")
        self.assertEqual([x["type"] for x in lines if x["type"] in ("model_call", "tool_call")],
                         ["model_call", "tool_call"])
        self.assertEqual([x["terminal_reason"] for x in lines if x["type"] == "end"], ["killed"])

    def test_the_planned_path_ends_killed_with_nothing_written(self):
        run_id = f"kill-{uuid.uuid4().hex[:8]}"
        with fixed_run(TASK, run_id, backend="tests.fakes:GoodPlanner") as run:
            control.kill("operator", "drill")
            out = executor.run_planned(run_id, fakes.T06_TEXT, bound=Bound())
            lines = read_trace(run.trace_path)
            with db.connect() as conn:
                writes = conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"]
        self.assertEqual(out.end_reason, "killed")
        self.assertEqual(len([x for x in lines if x["type"] == "tool_call"]), 1)
        self.assertEqual(writes, 0)
