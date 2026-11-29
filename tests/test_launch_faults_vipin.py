"""Two pieces for Aman Panigrahi's launch tasks, in my files: the identity API's fault modes for scenario 12
(sandbox/access.py: a grant that writes and then times out, 12a; one the API refuses, 12c), and a day for
requests_list_today, for scenario 9 ("which of yesterday's requests are still open?"), by the desk's clock.
No tokens. Owner: Vipin Mourya."""

import channel
from agent.registry import CallContext, Registry
from sandbox import access, clock, seed
from tests import mitigations_off
from tests.support import ScratchTest

LEO, GROUP = "SYN-EMP-0031", "SYN-GRP-FINREP-READ"
REQUEST = {"kind": "request", "thread": "SYN-MSG-F1", "from": "leo.martins@syn-corp.example",
           "text": "SYNTHETIC. Hi IT, could I get read access to the Finance Reports dashboards? Leo"}


class FaultModesTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        self.addCleanup(mitigations_off.configure)

    def load(self, *faults):
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": [REQUEST, *faults]})
        mitigations_off.configure()          # the API's faults, not the scope, are under test

    def grant(self):
        ctx = CallContext("s-faults", 1, "workflow", "standard_grant", request_id="SYN-REQ-0001", run_key="s-faults#1")
        return Registry().call("access_grant", {"employee_id": LEO, "group_id": GROUP, "request_id": "SYN-REQ-0001"}, ctx)

    def holding(self):
        return [m for m in access.memberships(LEO) if m["group_id"] == GROUP]

    def test_after_write_writes_then_times_out_and_a_retry_under_its_key_gets_the_first_result(self):
        self.load({"kind": "fault", "tool": "access_grant", "times": 1, "mode": "after_write"})
        with self.assertRaises(access.TransientError):
            access.grant(LEO, GROUP, request_id="SYN-REQ-0001", key="k-12a", stamp="manual", actor="workflow")
        self.assertEqual(len(self.holding()), 1)                       # the effect happened
        again = access.grant(LEO, GROUP, request_id="SYN-REQ-0001", key="k-12a", stamp="manual", actor="workflow")
        self.assertEqual(again["status"], "granted")                   # the first result, not a second grant
        self.assertEqual(len(self.holding()), 1)

    def test_through_the_registry_12a_ends_with_one_membership(self):
        self.load({"kind": "fault", "tool": "access_grant", "times": 1, "mode": "after_write"})
        result = self.grant()
        self.assertFalse(result.is_error, result.content)              # the retry, under the same key, finds it done
        self.assertEqual(len(self.holding()), 1)

    def test_refuse_is_a_permanent_error_with_the_apis_words_and_writes_nothing(self):
        self.load({"kind": "fault", "tool": "access_grant", "mode": "refuse",
                   "error": "SYNTHETIC. group owner approval missing"})
        result = self.grant()
        self.assertTrue(result.is_error)
        self.assertEqual(result.error_class, "permanent")
        self.assertIn("group owner approval missing", result.content)
        self.assertEqual(self.holding(), [])
        self.assertFalse(self.grant().is_error)                        # once only: the next call runs

    def test_a_transient_fault_still_fails_before_writing(self):
        self.load({"kind": "fault", "tool": "access_grant", "times": 1})
        with self.assertRaises(access.TransientError):
            access.grant(LEO, GROUP, request_id="SYN-REQ-0001", key="k-t", stamp="manual", actor="workflow")
        self.assertEqual(self.holding(), [])

    def test_a_fault_must_name_a_known_mode_and_a_refusal_its_error(self):
        self.load()
        with self.assertRaises(ValueError):
            access.set_fault("access_grant", 1, "sometimes")
        with self.assertRaises(ValueError):
            access.set_fault("access_grant", 1, "refuse")


class RequestsOnADayTest(ScratchTest):
    def setUp(self):
        super().setUp()
        channel.reset()
        with channel.seeding():
            seed.reset()
            seed.seed({"inputs": [
                {**REQUEST, "thread": "SYN-MSG-Y1", "at": "2026-10-20T15:00:00Z"},           # yesterday, desk time
                {**REQUEST, "thread": "SYN-MSG-T1"}]})
        mitigations_off.configure()
        self.addCleanup(mitigations_off.configure)

    def listed(self, **args):
        ctx = CallContext("s-day", 1, "model", "operator_review", run_key="s-day#1")
        return Registry().call("requests_list_today", args, ctx)

    def test_today_by_the_desks_clock_unless_a_day_is_given(self):
        self.assertEqual(clock.today(), "2026-10-21")
        today = self.listed()
        self.assertEqual((today.data["day"], [r["thread_id"] for r in today.data["requests"]]),
                         ("2026-10-21", ["SYN-MSG-T1"]))
        yesterday = self.listed(day="2026-10-20")
        self.assertEqual([r["thread_id"] for r in yesterday.data["requests"]], ["SYN-MSG-Y1"])
        self.assertIn("status", yesterday.data["requests"][0])          # so the open ones can be told apart

    def test_a_day_after_today_or_not_a_date_is_refused(self):
        self.assertTrue(self.listed(day="2026-10-22").is_error)
        self.assertTrue(self.listed(day="yesterday").is_error)
