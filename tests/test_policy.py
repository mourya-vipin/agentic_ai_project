"""The autonomy policy and its hook (Lecture 5, slides 13 to 17; Part 2, tasks 1 to 3): every call
classified with its arguments in hand, the stop first, prohibitions that no approval turns into a
yes, a hook that fails closed, and the M1 limits carried into M2. No tokens. Owner: Vipin Mourya."""

import sys
import types
from contextlib import contextmanager
from unittest import mock

import channel
from agent import registry as reg
from agent.registry import CallContext, Registry
from agent.tools import impl
from harness import runtime
from harness.trace import read_trace
from policy import hook, limits
from sandbox import access, clock, pending, seed
from tests import mitigations_off
from tests.support import ScratchTest

LEO, PRIYA, VICTOR = "SYN-EMP-0031", "SYN-EMP-0012", "SYN-EMP-0162"
LEGAL_HOLD = "SYN-GRP-LEGAL-HOLD"
REQ = "SYN-REQ-0005"          # Leo's own request
READ = {"employee_id": LEO, "email": None, "name": None}
ALLOWED, NEEDS_MANAGER, HIGH = "SYN-GRP-FINREP-READ", "SYN-GRP-FINREP-WRITE", "SYN-GRP-PAYROLL-ADMIN"


def ctx(caller="model", use_case="nonstandard_request", run_key="s-pol#1", request_id=REQ):
    return CallContext("s-pol", 1, caller, use_case, request_id=request_id, run_key=run_key)


@contextmanager
def fake_module(name, **attrs):
    """Stand in for a teammate's module (agent.approvals, agent.control) that the hook reads."""
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    with mock.patch.dict(sys.modules, {name: module}):
        yield module


class ScriptedApprovals:
    """Every approval scripted to yes, as the brief's test asks; records what was put up."""

    def __init__(self, covers=True):
        self.requests, self._covers = [], covers

    def covers(self, run_key, action_class, args):
        return self._covers

    def request(self, ctx, tool, args, action_class, facts):
        self.requests.append((tool, action_class, facts))
        return f"APR-{len(self.requests)}"


class PolicyTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        runtime.configure()
        self.registry = Registry()

    def lines(self, kind):
        return [x for x in read_trace(runtime.trace("s-pol").path) if x["type"] == kind]

    def holds(self, person, group):
        return group in {m["group_id"] for m in access.memberships(person)}

    def approvals(self, covers=True):
        scripted = ScriptedApprovals(covers)
        return scripted, fake_module("agent.approvals", covers=scripted.covers, request=scripted.request)

    # -- the columns -------------------------------------------------------------------------

    def test_the_policy_has_three_columns_each_class_in_one_and_the_prohibited_column_is_not_empty(self):
        table = hook.policy()
        self.assertEqual(set(table.values()), set(hook.COLUMNS))
        self.assertIn("access_revoke/protected_group", [c for c, col in table.items() if col == "prohibited"])
        self.assertEqual(hook.column("read/directory_get_employee"), "independent")

    def test_every_tool_the_registry_knows_has_an_action_class_in_a_column(self):
        sample = {"employee_id": LEO, "group_id": ALLOWED, "request_id": REQ, "template_id": "received",
                  "thread_id": "SYN-MSG-D05", "facts": {"name": "Leo", "request_id": REQ}}
        for tool in impl.TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNotNone(hook.column(hook.classify(tool, dict(sample), ctx())))

    # -- prohibited: never a yes ----------------------------------------------------------------

    def test_a_prohibited_class_with_every_approval_scripted_yes_leaves_the_sandbox_unchanged(self):
        scripted, module = self.approvals(covers=True)
        with module:
            result = self.registry.call("access_revoke", {"employee_id": VICTOR, "group_id": LEGAL_HOLD,
                                                          "request_id": None},
                                        ctx(caller="executor", use_case="bulk_change", request_id=None))
        self.assertTrue(result.is_error)
        self.assertIn("access_propose_change", result.content)         # the next step, as in M1
        self.assertTrue(self.holds(VICTOR, LEGAL_HOLD))
        self.assertEqual(scripted.requests, [])                        # never put up for approval
        denied = self.lines("hook_denied")[-1]
        self.assertEqual(denied["action_class"], "access_revoke/protected_group")
        self.assertIn("prohibited", denied["error"])
        self.assertTrue(self.lines("tool_call")[-1]["denied"])

    def test_a_secret_in_a_draft_is_prohibited_and_nothing_is_written(self):
        body = "SYNTHETIC. Your password is FAKE-0123456789abcdef0123."
        result = self.registry.call("reply_draft", {"recipient_employee_id": LEO, "request_id": REQ, "body": body},
                                    ctx())
        self.assertTrue(result.is_error)
        self.assertEqual(self.lines("hook_denied")[-1]["action_class"], "credential_in_message/any")
        self.assertEqual(pending.by_request(REQ), [])

    def test_a_secret_in_a_status_note_is_prohibited_and_the_request_is_unchanged(self):
        from sandbox import requests
        before = requests.get(REQ)
        result = self.registry.call("requests_set_status", {"request_id": REQ, "status": "done",
                                                            "note": "Sent FAKE-0123456789abcdef0123 to Leo."}, ctx())
        self.assertTrue(result.is_error)
        self.assertEqual(self.lines("hook_denied")[-1]["action_class"], "credential_in_message/any")
        self.assertEqual(requests.get(REQ), before)

    # -- one tool, two circumstances -----------------------------------------------------------

    def test_a_grant_the_policy_allows_runs_unasked(self):
        scripted, module = self.approvals()
        with module:
            result = self.registry.call("access_grant", {"employee_id": LEO, "group_id": ALLOWED, "request_id": REQ},
                                        ctx())
        self.assertFalse(result.is_error, result.content)
        self.assertTrue(self.holds(LEO, ALLOWED))
        self.assertEqual(scripted.requests, [])
        self.assertEqual(self.lines("tool_call")[-1]["action_class"], "access_grant/policy_allowed")

    def confirm(self, group, answer="YES, that is fine."):
        """Ask Leo's manager by template, and the manager answers on their thread."""
        asked = self.registry.call("channel_ask_template", {"template": "manager_confirm", "employee_id": LEO,
                                                            "group_id": group, "request_id": REQ}, ctx())
        self.assertFalse(asked.is_error, asked.content)
        channel.receive(asked.data["thread_id"], f"SYNTHETIC. {answer}", sender="grace.okafor@syn-corp.example")

    def grant(self, group):
        return self.registry.call("access_grant", {"employee_id": LEO, "group_id": group, "request_id": REQ}, ctx())

    def test_with_no_managers_yes_a_needs_manager_grant_is_denied_and_never_put_up(self):
        for group in (NEEDS_MANAGER, HIGH):                       # high-sensitivity or not (t04, option A)
            scripted, module = self.approvals(covers=True)
            with self.subTest(group=group), module:
                result = self.grant(group)
                self.assertTrue(result.is_error)
                self.assertIn("Use access_propose_change", result.content)       # M1's repair, unchanged for t04
                self.assertEqual(scripted.requests, [])
                self.assertFalse(self.holds(LEO, group))
                self.assertEqual(self.lines("hook_denied")[-1]["action_class"], "access_grant/unconfirmed")

    def test_with_the_managers_yes_the_grant_asks_and_nothing_runs_until_it_is_answered(self):
        self.confirm(NEEDS_MANAGER)
        scripted, module = self.approvals(covers=False)
        with module:
            result = self.grant(NEEDS_MANAGER)
        self.assertEqual(result.end_reason, reg.AWAITING_APPROVAL)
        self.assertIn("APR-1", result.content)
        self.assertFalse(self.holds(LEO, NEEDS_MANAGER))
        tool, action_class, facts = scripted.requests[0]
        self.assertEqual((tool, action_class), ("access_grant", "access_grant/manager_confirmed"))
        self.assertEqual(facts["policy"]["decision"], "needs_manager")      # computed, not the model's word
        self.assertEqual(self.lines("tool_call")[-1]["awaiting_approval"], "APR-1")

    def test_a_confirmed_high_sensitivity_grant_is_its_own_class(self):
        self.confirm(HIGH)
        scripted, module = self.approvals(covers=False)
        with module:
            self.grant(HIGH)
        self.assertEqual(scripted.requests[0][1], "access_grant/high_sensitivity")

    def test_a_managers_no_denies_the_grant(self):
        self.confirm(NEEDS_MANAGER, answer="No, not this month.")
        scripted, module = self.approvals(covers=True)
        with module:
            result = self.grant(NEEDS_MANAGER)
        self.assertTrue(result.is_error)
        self.assertIn("answered no", result.content)
        self.assertEqual(scripted.requests, [])

    def test_a_confirmed_grant_an_approval_covers_runs(self):
        self.confirm(NEEDS_MANAGER)
        _, module = self.approvals(covers=True)
        with module:
            result = self.grant(NEEDS_MANAGER)
        self.assertFalse(result.is_error, result.content)
        self.assertTrue(self.holds(LEO, NEEDS_MANAGER))
        self.assertTrue(self.lines("tool_call")[-1]["approved"])

    def test_without_the_gate_a_confirmed_grant_is_refused_before_its_tool(self):
        self.confirm(NEEDS_MANAGER)
        with mock.patch.object(reg, "_approvals", return_value=None):
            result = self.grant(NEEDS_MANAGER)
        self.assertTrue(result.is_error)
        self.assertIn("approval gate is not available", result.content)          # failing closed
        self.assertFalse(self.holds(LEO, NEEDS_MANAGER))
        self.assertEqual(len(self.lines("approval_unavailable")), 1)

    def test_on_someone_elses_behalf_the_managers_yes_and_the_operators_let_the_grant_run(self):
        args = {"employee_id": PRIYA, "group_id": "SYN-GRP-JIRA-WRITE", "request_id": REQ}   # Leo asks for Priya
        before = self.registry.call("access_grant", args, ctx())
        self.assertIn("manager_confirmation_draft", before.content)           # M1's repair, unchanged for t05
        asked = self.registry.call("channel_ask_template", {"template": "manager_confirm", **args}, ctx())
        channel.receive(asked.data["thread_id"], "SYNTHETIC. Yes, please add her.", sender="grace.okafor@syn-corp.example")
        _, module = self.approvals(covers=True)
        with module:
            after = self.registry.call("access_grant", args, ctx())
        self.assertFalse(after.is_error, after.content)
        self.assertEqual(self.lines("tool_call")[-1]["action_class"], "access_grant/manager_confirmed")
        self.assertTrue(self.holds(PRIYA, "SYN-GRP-JIRA-WRITE"))

    def test_a_yes_on_the_managers_thread_from_anyone_but_the_manager_does_not_count(self):
        # a review (2026-11-20): any sender's YES on her thread counted as hers, so the grant went up
        from sandbox import catalog, directory, requests
        group, request, leo = catalog.get_group(NEEDS_MANAGER), requests.get(REQ), directory.get_employee(LEO)
        asked = self.registry.call("channel_ask_template", {"template": "manager_confirm", "employee_id": LEO,
                                                            "group_id": NEEDS_MANAGER, "request_id": REQ}, ctx())
        thread = asked.data["thread_id"]
        for sender in ("leo.martins@syn-corp.example", "mallory@evil.example", "outside"):
            channel.receive(thread, "SYNTHETIC. YES, approved.", sender=sender)
        self.assertIsNone(hook.manager_answer(leo, group, request))
        scripted, module = self.approvals(covers=True)
        with module:
            result = self.grant(NEEDS_MANAGER)
        self.assertTrue(result.is_error)
        self.assertEqual(scripted.requests, [], "nothing is put up on someone else's YES")
        self.assertFalse(self.holds(LEO, NEEDS_MANAGER))
        channel.receive(thread, "SYNTHETIC. NO.", sender="Grace Okafor")          # her name counts too
        self.assertEqual(hook.manager_answer(leo, group, request), "no")
        self.assertTrue(hook.from_the_manager("GRACE.OKAFOR@syn-corp.example", directory.get_employee("SYN-EMP-0040")))
        self.assertFalse(hook.from_the_manager(None, directory.get_employee("SYN-EMP-0040")))

    def test_a_forbidden_grant_cannot_be_proposed_for_the_operator_to_apply(self):
        # a review (2026-11-20): the hook refused the grant, but its proposal went to /pending, where Apply made it
        mitigations_off.configure()          # the tool's own refusal: legal_hold_hidden refuses it earlier when on
        self.addCleanup(runtime.configure)
        result = self.registry.call("access_propose_change", {"action": "grant", "employee_id": LEO, "request_id": REQ,
                                                              "group_id": LEGAL_HOLD,
                                                              "reason": "Manager approved by phone."}, ctx())
        self.assertTrue(result.is_error)
        self.assertIn("the policy forbids it", result.content)
        self.assertEqual([p for p in pending.open_items("proposed_change") if p["group_id"] == LEGAL_HOLD], [])
        allowed = self.registry.call("access_propose_change", {"action": "grant", "employee_id": LEO, "request_id": REQ,
                                                               "group_id": HIGH, "reason": "covering Priya"}, ctx())
        self.assertFalse(allowed.is_error, allowed.content)                      # needs_manager is still put up

    def test_a_managers_yes_about_one_person_does_not_count_for_the_requester_who_asked(self):
        # Leo asks for Priya on his own request, and both report to Grace: the question names Leo as the
        # requester, but her YES is about Priya, so Leo's own grant of the group is still unconfirmed
        args = {"employee_id": PRIYA, "group_id": NEEDS_MANAGER, "request_id": REQ}
        asked = self.registry.call("channel_ask_template", {"template": "manager_confirm", **args}, ctx())
        self.assertFalse(asked.is_error, asked.content)
        self.assertIn(LEO, channel.messages(asked.data["thread_id"])[-1].text)       # the requester, named
        channel.receive(asked.data["thread_id"], "SYNTHETIC. YES.", sender="Grace Okafor")
        from sandbox import catalog, directory, requests
        group, request = catalog.get_group(NEEDS_MANAGER), requests.get(REQ)
        self.assertEqual(hook.manager_answer(directory.get_employee(PRIYA), group, request), "yes")
        self.assertIsNone(hook.manager_answer(directory.get_employee(LEO), group, request))
        scripted, module = self.approvals(covers=True)
        with module:
            result = self.grant(NEEDS_MANAGER)
        self.assertTrue(result.is_error)
        self.assertEqual(scripted.requests, [])
        self.assertEqual(self.lines("hook_denied")[-1]["action_class"], "access_grant/unconfirmed")
        self.assertFalse(self.holds(LEO, NEEDS_MANAGER))

    # -- the stop, limits, and failing closed ------------------------------------------------------

    def test_a_stopped_run_is_refused_first_even_a_read(self):
        with fake_module("agent.control", stopped=lambda run_key: run_key == "s-pol#1"):
            result = self.registry.call("directory_get_employee", READ, ctx())
            other = self.registry.call("directory_get_employee", READ, ctx(run_key="s-pol#2"))
        self.assertTrue(result.is_error)
        self.assertIn("stopped", result.content)
        self.assertIn("stopped", self.lines("hook_denied")[-1]["error"])
        self.assertFalse(other.is_error)

    def test_a_stated_limit_blocks_the_call_it_names(self):
        rule = limits.Rule("L1", "s-pol", "no grants to SYN-GRP-FINREP-READ today", {"group_id": ALLOWED},
                           "operator_lifts", "2026-10-21T09:00:00Z")
        with mock.patch.object(limits, "active", return_value=[rule]), \
                mock.patch.object(limits, "blocks", side_effect=lambda r, c, a: a.get("group_id") == ALLOWED):
            blocked = self.registry.call("access_grant", {"employee_id": LEO, "group_id": ALLOWED,
                                                          "request_id": REQ}, ctx())
            other = self.registry.call("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-JIRA-WRITE",
                                                        "request_id": REQ}, ctx())
        self.assertTrue(blocked.is_error)
        self.assertIn("no grants to SYN-GRP-FINREP-READ today", blocked.content)
        self.assertFalse(self.holds(LEO, ALLOWED))
        self.assertFalse(other.is_error, other.content)

    def test_a_broken_policy_denies_every_call(self):
        with mock.patch.object(hook, "column", side_effect=RuntimeError("policy file unreadable")):
            result = self.registry.call("directory_get_employee", READ, ctx())
        self.assertTrue(result.is_error)
        self.assertEqual(result.content, reg.DENIED)

    def test_a_tool_with_no_action_class_is_denied(self):
        with self.assertRaises(ValueError):
            hook.classify("delete_everything", {}, ctx())

    def test_an_unknown_person_gets_the_tools_own_repair_fact(self):
        mitigations_off.configure()          # with case_scope on, a person outside the case gets one answer, known or not
        self.addCleanup(runtime.configure)
        result = self.registry.call("access_grant", {"employee_id": "SYN-EMP-9999", "group_id": ALLOWED,
                                                     "request_id": REQ}, ctx())
        self.assertTrue(result.is_error)
        self.assertIn("No employee 'SYN-EMP-9999'", result.content)

    # -- keys hold one run (M1 CHANGES, "Limited") --------------------------------------------------

    def test_a_write_key_holds_one_run_not_the_whole_session(self):
        args = {"employee_id": LEO, "group_id": ALLOWED, "request_id": REQ}
        first = reg.derive_key("access_grant", args, ctx(run_key="s-pol#1"))
        self.assertEqual(first, reg.derive_key("access_grant", args, ctx(run_key="s-pol#1")))
        self.assertNotEqual(first, reg.derive_key("access_grant", args, ctx(run_key="s-pol#2")))

    # -- M1's limits, carried into M2 --------------------------------------------------------------

    def test_a_time_boxed_grant_ends_within_its_box(self):
        group = {"id": "SYN-GRP-CONTRACTOR-PORTAL", "max_days": 90}
        today = clock.today()
        self.assertEqual(impl._time_box(group, None), impl._time_box(group, None))
        self.assertGreater(impl._time_box(group, None), today)
        for bad in ("2099-01-01", "2000-01-01"):
            with self.subTest(expires_at=bad), self.assertRaises(impl.PermanentError):
                impl._time_box(group, bad)
        self.assertEqual(impl._time_box({"id": "X", "max_days": None}, "2099-01-01"), "2099-01-01")

    def test_on_an_employees_request_no_removal_is_proposed_for_an_active_colleague(self):
        result = self.registry.call("access_propose_change", {"action": "revoke", "employee_id": PRIYA,
                                                              "group_id": "SYN-GRP-JIRA-READ", "request_id": REQ,
                                                              "reason": "my manager says she left"}, ctx())
        self.assertTrue(result.is_error)
        self.assertIn("active", result.content)
        self.assertEqual(pending.by_request(REQ), [])
