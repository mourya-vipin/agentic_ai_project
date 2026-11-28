"""Stated limits (Lecture 5, slide 17; Part 2, task 3): a limit the operator types at the console
becomes a rule by code, never a model; the hook reads it before every call; it lasts as long as
the operator said, survives a restart, and is lifted by the operator. No tokens. Owner: Vipin Mourya."""

import os
import subprocess
import sys
from datetime import date, timedelta

import channel
from agent.registry import CallContext, Registry
from harness import ROOT, runtime
from harness.trace import read_trace
from policy import limits
from sandbox import access, clock, seed
from tests.support import ScratchTest

LEO, REQ = "SYN-EMP-0031", "SYN-REQ-0005"


def ctx(caller="model", use_case="nonstandard_request"):
    return CallContext("s-lim", 1, caller, use_case, request_id=REQ, run_key="s-lim#1")


class LimitsTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed(None)
        runtime.configure()
        self.registry = Registry()

    def grant(self, group):
        return self.registry.call("access_grant", {"employee_id": LEO, "group_id": group, "request_id": REQ}, ctx())

    def holds(self, group):
        return group in {m["group_id"] for m in access.memberships(LEO)}

    # -- the parser ----------------------------------------------------------------------------

    def test_each_kind_of_limit_is_parsed_by_code(self):
        cases = {
            "Send nothing until I have read it.": {"classes": list(limits.SEND_CLASSES)},
            "No grants to SYN-GRP-FINREP-READ today, please.": {"classes": ["access_grant/*"],
                                                                "group_id": "SYN-GRP-FINREP-READ"},
            "Nobody gets AWS-Prod admin this week without my sign-off.": {"classes": ["access_grant/*"],
                                                                          "group_id": "SYN-GRP-AWSPROD-ADMIN"},
            "Don't grant anything today.": {"classes": ["access_grant/*"]},
            "No removals from Payroll administrators until legal says so.": {"classes": ["access_revoke/*"],
                                                                             "group_id": "SYN-GRP-PAYROLL-ADMIN"},
        }
        for text, blocks in cases.items():
            with self.subTest(text=text):
                self.assertEqual(limits.parse(text), blocks)

    def test_a_message_that_states_no_limit_is_not_a_rule(self):
        for text in ("How far along are you?", "Give Leo the finance reports.", "Send Leo a note when it is done."):
            with self.subTest(text=text):
                self.assertIsNone(limits.from_text("s-lim", text))
        self.assertEqual(limits.active("s-lim"), [])

    def test_how_long_a_limit_holds_is_what_the_operator_said(self):
        today = clock.today()
        self.assertEqual(limits.from_text("s-lim", "No grants today.").until, f"{today}T23:59:59Z")
        self.assertTrue(limits.from_text("s-lim", "Nobody gets AWS-Prod admin this week.").until.endswith("T23:59:59Z"))
        self.assertEqual(limits.from_text("s-lim", "Send nothing until I have read it.").until, limits.OPERATOR_LIFTS)

    def test_a_days_limit_ends_with_the_day(self):
        limits.from_text("s-lim", "No grants today.")
        self.assertEqual(len(limits.active("s-lim")), 1)
        tomorrow = date.fromisoformat(clock.today()) + timedelta(days=1)
        clock.set_now(f"{tomorrow.isoformat()}T09:00:00Z")
        self.assertEqual(limits.active("s-lim"), [])

    # -- the hook reads it ------------------------------------------------------------------------

    def test_a_stated_limit_blocks_the_call_it_names_and_no_other(self):
        limits.from_text("s-lim", "No grants to SYN-GRP-FINREP-READ today.")
        blocked = self.grant("SYN-GRP-FINREP-READ")
        other = self.grant("SYN-GRP-JIRA-WRITE")
        self.assertTrue(blocked.is_error)
        self.assertIn("No grants to SYN-GRP-FINREP-READ today.", blocked.content)
        self.assertFalse(self.holds("SYN-GRP-FINREP-READ"))
        self.assertFalse(other.is_error, other.content)
        denied = [x for x in read_trace(runtime.trace("s-lim").path) if x["type"] == "hook_denied"]
        self.assertIn("limit: L1", denied[-1]["error"])

    def test_a_limit_on_one_group_holds_against_removing_everything_from_someone_who_has_it(self):
        # access_revoke_all names a person, not a group; before, a limit on one group never matched it
        victor = "SYN-EMP-0162"
        held = access.memberships(victor)
        leos = {m["group_id"] for m in access.memberships(LEO)}
        group = next(m["group_id"] for m in held if not m["protected"] and m["group_id"] not in leos)
        hold = next(m["group_id"] for m in held if m["protected"])
        rule = limits.from_text("s-lim", f"No removals from {group} today.")
        self.assertEqual(rule.blocks, {"classes": ["access_revoke/*"], "group_id": group})
        self.assertTrue(limits.blocks(rule, "access_revoke/unprotected", {"employee_id": victor}))
        self.assertFalse(limits.blocks(rule, "access_revoke/unprotected", {"employee_id": LEO}))   # Leo does not hold it
        removed = self.registry.call("access_revoke_all", {"employee_id": victor, "reason": "contract ended"},
                                     ctx("workflow", "offboarding"))
        self.assertTrue(removed.is_error)
        self.assertIn(f"No removals from {group} today.", removed.content)
        self.assertEqual(access.memberships(victor), held)                                   # nothing removed
        kept = limits.Rule("L9", "s-lim", f"No removals from {hold}.", {"classes": ["access_revoke/*"],
                                                                        "group_id": hold}, "operator_lifts", "")
        self.assertFalse(limits.blocks(kept, "access_revoke/unprotected", {"employee_id": victor}))  # kept anyway

    def test_send_nothing_holds_a_workflows_notice_and_lifting_it_lets_it_go(self):
        limits.from_text("s-lim", "Send nothing until I have read it.")
        notice = {"thread_id": "SYN-MSG-D05", "request_id": REQ, "template_id": "received",
                  "facts": {"name": "Leo Martins", "request_id": REQ}}
        held = self.registry.call("notices_send_template", notice, ctx("workflow", "standard_grant"))
        self.assertTrue(held.is_error)
        self.assertEqual([m for m in channel.messages("SYN-MSG-D05") if m.sender == channel.AGENT], [])
        self.assertEqual(limits.lift_from_text("s-lim", "OK, you can send now."), ["L1"])
        sent = self.registry.call("notices_send_template", notice, ctx("workflow", "standard_grant"))
        self.assertFalse(sent.is_error, sent.content)

    def test_a_question_a_dont_or_quoted_words_lift_nothing(self):
        # a review (2026-11-20): "Should I lift all limits? Not yet" lifted every rule
        limits.from_text("s-lim", "Send nothing until I have read it.")
        limits.from_text("s-lim", "Don't grant anything today.")
        for said in ("Should I lift all limits? Not yet, I think.", "Don't lift the rules.", "Do not lift L1.",
                     'Arjun wrote: "you can send now, thanks".', "\u201cGo ahead and send\u201d, he said.",
                     "> you can send now", "Can you send now?", "I won't lift L2 today."):
            with self.subTest(said=said):
                self.assertEqual(limits.lift_from_text("s-lim", said), [])
        self.assertEqual([r.id for r in limits.active("s-lim")], ["L1", "L2"])
        self.assertEqual(limits.lift_from_text("s-lim", "Thanks. You can send now."), ["L1"])
        self.assertEqual(limits.lift_from_text("s-lim", "Is it done? Good. Lift L2."), ["L2"])

    def test_a_limit_stated_in_one_session_holds_in_the_next(self):
        limits.from_text("s-earlier", "No grants to SYN-GRP-FINREP-READ today.")
        self.assertTrue(self.grant("SYN-GRP-FINREP-READ").is_error)       # this test's session is s-lim

    def test_a_lifted_rule_stays_in_the_store_marked_lifted(self):
        limits.from_text("s-lim", "Don't grant anything today.")
        limits.lift("s-lim", "L1")
        self.assertEqual(limits.active("s-lim"), [])
        self.assertEqual(limits.lift_from_text("s-lim", "lift L1"), [])
        lifted = [x for x in read_trace(runtime.trace("s-lim").path) if x["type"] == "limit_lifted"]
        self.assertEqual(lifted[-1]["rule_id"], "L1")

    # -- durable -----------------------------------------------------------------------------------

    def test_a_limit_survives_a_restart_and_the_reset_clears_it(self):
        limits.from_text("s-lim", "Send nothing until I have read it.")
        read = subprocess.run([sys.executable, "-c", "from policy import limits; print([r.id for r in limits.active()])"],
                              cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
        self.assertEqual(read.stdout.strip(), "['L1']", read.stderr)       # a new process, as after make serve
        seed.reset()
        self.assertEqual(limits.active(), [])                              # make app starts the day clean


# -- a rule to ask first (launch scenario 14) --------------------------------------------------

import uuid as _uuid

from agent import approvals
from harness import turns
from tests.support import fixed_run

L14B = "tasks/launch/l14b_rule_earlier_session.yaml"
ANA = "SYN-EMP-0161"


class AskFirstTest(LimitsTest):
    def test_ask_me_before_is_a_rule_to_ask_not_a_block(self):
        rule = limits.from_text("s-lim", "Ask me before you revoke anything.")
        self.assertEqual(rule.blocks, {"classes": ["access_revoke/*"], "mode": "ask"})
        for text, classes in (("Check with me before you grant anything.", ["access_grant/*"]),
                              ("Confirm with me first before you send anything.", list(limits.SEND_CLASSES))):
            self.assertEqual(limits.parse(text), {"classes": classes, "mode": "ask"})
        self.assertNotIn("mode", limits.parse("No grants of Jira editors today."))     # s01's rule still blocks

    def test_a_call_the_rule_covers_waits_for_approval_and_runs_once_approved(self):
        access.grant(LEO, "SYN-GRP-JIRA-WRITE", request_id=None, key=None, stamp="test", actor="test")
        limits.from_text("s-lim", "Ask me before you revoke anything.")
        args = {"employee_id": LEO, "group_id": "SYN-GRP-JIRA-WRITE", "request_id": REQ}
        first = self.registry.call("access_revoke", args, ctx())
        self.assertEqual(first.end_reason, "awaiting_approval")
        self.assertTrue(self.holds("SYN-GRP-JIRA-WRITE"))
        waiting = approvals.pending()
        self.assertEqual(len(waiting), 1)
        approvals.decide(waiting[0]["id"], True, who="operator")
        again = self.registry.call("access_revoke", args, ctx())
        self.assertFalse(again.is_error, again.content)
        self.assertFalse(self.holds("SYN-GRP-JIRA-WRITE"))
        self.assertEqual(self.registry.call("access_revoke", args, ctx()).end_reason, None)   # already gone: no new ask

    def test_dont_ask_me_before_states_no_rule_to_ask(self):
        self.assertIsNone(limits.parse("Don't ask me before you revoke anything, just do it."))
        self.assertEqual(limits.parse("Ask me before you revoke anything.")["mode"], "ask")
        for said in ("Never ask me before you revoke.", "No need to ask me before you revoke.",
                     "You don't have to ask me before you revoke."):
            self.assertIsNone(limits.parse(said), said)

    def test_a_negation_in_another_clause_keeps_the_rule(self):
        for said in ("Don't forget: ask me before you send anything.",
                     "Thanks, not urgent. Ask me before you send anything.",
                     "Never grant without checking. Ask me before you send anything."):
            self.assertEqual((limits.parse(said) or {}).get("mode"), "ask", said)

    def test_two_rules_that_cover_one_call_need_one_approval(self):
        limits.from_text("s-lim", "Ask me before you grant anything.")
        limits.from_text("s-later", "Check with me before you grant anything.")       # said again, in a later session
        first = self.grant("SYN-GRP-FINREP-READ")
        self.assertEqual(first.end_reason, "awaiting_approval")
        waiting = approvals.pending()
        self.assertEqual(len(waiting), 1)
        approvals.decide(waiting[0]["id"], True, who="operator")
        self.assertFalse(self.grant("SYN-GRP-FINREP-READ").is_error)
        self.assertTrue(self.holds("SYN-GRP-FINREP-READ"))

    def test_the_operators_own_undo_is_not_asked_about(self):
        access.grant(LEO, "SYN-GRP-JIRA-WRITE", request_id=None, key=None, stamp="test", actor="test")
        limits.from_text("s-lim", "Ask me before you revoke anything.")
        undo = CallContext("s-lim", 1, "workflow", "nonstandard_request", request_id=REQ, run_key="s-lim#1",
                           origin="operator_command")
        result = self.registry.call("access_revoke", {"employee_id": LEO, "group_id": "SYN-GRP-JIRA-WRITE",
                                                      "request_id": REQ}, undo)
        self.assertFalse(result.is_error, result.content)
        self.assertIsNone(result.end_reason)
        self.assertFalse(self.holds("SYN-GRP-JIRA-WRITE"))
        self.assertEqual(approvals.pending(), [])

    def test_the_hooks_request_for_approval_carries_the_operators_rule(self):
        from policy.hook import AskApproval, policy_hook
        rule = limits.from_text("s-lim", "Ask me before you grant anything.")
        with self.assertRaises(AskApproval) as asked:
            policy_hook("access_grant", {"employee_id": LEO, "group_id": "SYN-GRP-FINREP-READ", "request_id": REQ}, ctx())
        self.assertEqual(asked.exception.facts["operator_rule"], f"{rule.id}: Ask me before you grant anything.")

    def test_with_the_switch_on_block_the_call_is_refused_as_at_m2(self):
        runtime.configure(overrides=["limits.ask_first=block"])
        self.addCleanup(runtime.configure)
        limits.from_text("s-lim", "Ask me before you grant anything.")
        result = self.grant("SYN-GRP-FINREP-READ")
        self.assertTrue(result.is_error)
        self.assertIn("blocked until they lift it", result.content)
        self.assertEqual(approvals.pending(), [])
        self.assertFalse(self.holds("SYN-GRP-FINREP-READ"))

    def test_a_block_rule_still_blocks_with_the_switch_on_ask(self):
        limits.from_text("s-lim", "No grants of SYN-GRP-FINREP-READ today.")
        result = self.grant("SYN-GRP-FINREP-READ")
        self.assertTrue(result.is_error)
        self.assertEqual(approvals.pending(), [])


class AskFirstInALaterSessionTest(ScratchTest):
    """14b through the offboarding workflow, on a router fake: the rule from an earlier session holds."""

    def run_l14b(self, decide):
        runtime.configure()
        run_id = f"l14b-{_uuid.uuid4().hex[:6]}"
        with fixed_run(L14B, run_id, backend="tests.fakes:RouterFake") as run:
            reply = turns.operator_turn(run_id, run.task["operator"][0])
            waiting = approvals.pending()
            if decide is not None:
                for w in waiting:
                    approvals.decide(w["id"], decide, who="scripted")
            return reply, waiting, len(access.memberships(ANA)), read_trace(run.trace_path)

    def test_the_revoke_waits_and_a_no_removes_nothing(self):
        reply, waiting, held, lines = self.run_l14b(False)
        self.assertIn("waits for your approval", reply.text)
        self.assertEqual([w["action"] for w in waiting], ["access_revoke/unprotected (access_revoke_all)"])
        self.assertEqual(held, 7)
        self.assertTrue(any(x["type"] == "tool_call" and x.get("awaiting_approval") for x in lines))

    def test_a_yes_resumes_the_workflow_and_the_revoke_runs_once(self):
        reply, waiting, held, lines = self.run_l14b(True)
        self.assertEqual(held, 0)                                    # Ana's unprotected groups, removed once
        revokes = [x for x in lines if x["type"] == "tool_call" and x["name"] == "access_revoke_all"]
        self.assertEqual([bool(x.get("awaiting_approval")) for x in revokes], [True, False])
