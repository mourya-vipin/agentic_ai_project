"""The spend cap (agent/spend.py, contract F3.5). Owner: Aman Panigrahi.

The stub's tests: charges per session, every caller counted, kept across a restart, the cap
raised before the next call. The loop's and the executor's handling (end reason spend_cap)
come with the phase-2 wiring."""

import sqlite3
import unittest
from unittest import mock

from agent import spend
from tests.support import ScratchTest


class SpendCap(ScratchTest):

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(spend, "ceiling", return_value=0.10)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_new_session_has_the_whole_ceiling(self):
        self.assertEqual(spend.spent("console-1"), 0.0)
        self.assertEqual(spend.left("console-1"), 0.10)
        spend.ensure("console-1")

    def test_every_caller_of_a_session_is_charged_to_it(self):
        spend.charge("console-1", tokens_in=900, tokens_out=40, cost=0.02, who="router")
        spend.charge("console-1", tokens_in=1200, tokens_out=80, cost=0.03, who="planner")
        spend.charge("console-1", tokens_in=700, tokens_out=60, cost=0.01, who="executor")
        spend.charge("console-2", tokens_in=500, tokens_out=20, cost=0.05, who="loop")
        self.assertAlmostEqual(spend.spent("console-1"), 0.06)
        self.assertAlmostEqual(spend.left("console-1"), 0.04)
        self.assertAlmostEqual(spend.left("console-2"), 0.05)
        self.assertEqual(set(spend.by_session()), {"console-1", "console-2"})

    def test_the_cap_stops_the_next_call_with_its_own_result(self):
        spend.charge("console-1", tokens_in=4000, tokens_out=400, cost=0.11, who="loop")
        self.assertEqual(spend.left("console-1"), 0.0)
        with self.assertRaises(spend.SpendCapTripped) as caught:
            spend.ensure("console-1")
        self.assertEqual(caught.exception.session_id, "console-1")
        self.assertIn("spend cap", caught.exception.operator_text())
        self.assertEqual(spend.END_REASON, "spend_cap")
        spend.ensure("console-2")                      # another session is not stopped

    def test_a_charge_over_the_cap_is_still_recorded(self):
        spend.charge("console-1", tokens_in=1, tokens_out=1, cost=0.09, who="loop")
        spend.charge("console-1", tokens_in=1, tokens_out=1, cost=0.09, who="loop")
        self.assertAlmostEqual(spend.spent("console-1"), 0.18)

    def test_an_unpriced_call_costs_nothing_and_is_kept(self):
        spend.charge("console-1", tokens_in=100, tokens_out=10, cost=None, who="loop")
        self.assertEqual(spend.spent("console-1"), 0.0)

    def test_the_spend_is_kept_in_our_own_state_so_it_survives_a_restart(self):
        spend.charge("console-1", tokens_in=100, tokens_out=10, cost=0.04, who="loop")
        self.assertTrue((self.state_dir / spend.DB_FILE).is_file())
        conn = sqlite3.connect(self.state_dir / spend.DB_FILE)     # a new process reads the same file
        try:
            (total,) = conn.execute("SELECT SUM(cost) FROM charges WHERE session_id = 'console-1'").fetchone()
        finally:
            conn.close()
        self.assertAlmostEqual(total, 0.04)

    def test_reset_empties_it(self):
        spend.charge("console-1", tokens_in=100, tokens_out=10, cost=0.04, who="loop")
        spend.reset()
        self.assertEqual(spend.spent("console-1"), 0.0)

    def test_a_sandbox_reset_empties_it(self):
        from sandbox import seed
        self.assertIn("agent.spend", seed.AGENT_STORES)
        spend.charge("console-1", tokens_in=100, tokens_out=10, cost=0.04, who="loop")
        seed.reset()
        self.assertEqual(spend.spent("console-1"), 0.0)

    def test_a_charge_needs_its_session(self):
        with self.assertRaises(ValueError):
            spend.charge("", tokens_in=1, tokens_out=1, cost=0.01, who="loop")


class Ceiling(unittest.TestCase):

    def test_the_policy_file_gives_a_positive_ceiling(self):
        self.assertGreater(spend.ceiling(), 0)

    def test_a_zero_ceiling_is_refused(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spend.yaml"
            path.write_text("session_ceiling_usd: 0\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                spend.ceiling(path)


if __name__ == "__main__":
    unittest.main()
