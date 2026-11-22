"""experiments/analysis/session.py, on the committed results: the long session's table in M2.md,
Part 1, task 6, recomputes from results/. Free: it reads committed run records. Owner: Shruti Tewaney."""

from __future__ import annotations

import unittest
from pathlib import Path

from experiments.analysis import session

free = True
RESULTS = Path(__file__).resolve().parent.parent / "results"


class SessionAnalysisTest(unittest.TestCase):

    def test_the_final_release_check_recomputes_as_m2_gives_it(self):
        a = session.arm(RESULTS / "release-final")
        self.assertEqual((a["passed"], a["runs"]), (2, 3))
        self.assertEqual(a["tokens_a_run"], [90638, 130423])
        self.assertEqual(a["largest_call"], 7991)
        self.assertEqual(a["compacted_runs"], 3)
        self.assertEqual((a["tokens_before"], a["tokens_after"]), ([3312, 3493], [2145, 2270]))
        self.assertEqual(a["notes_left_out_calls"], 0)

    def test_an_arm_that_never_compacted_and_left_the_notes_out_says_so(self):
        a = session.arm(RESULTS / "s01-compaction")
        self.assertEqual(a["compacted_runs"], 0)
        self.assertEqual((a["notes_left_out_calls"], a["notes_left_out_runs"]), (6, 3))
        self.assertIn("| none | 6 call(s), in 3 run(s) |", session.show(a))


if __name__ == "__main__":
    unittest.main()
