"""The release gate's statistics (final submission, Part 1, task 3), each against a case worked by
hand. The pass@k, pass^k, spread and interval cases are Assignment 7's (Lecture 7, slides 10 and
18 to 20). No tokens. Owner: Shruti Tewaney."""

import unittest
from math import comb, sqrt

from eval import stats

OLD = [61.0, 63.5, 59.5, 62.0, 64.5, 61.5, 62.5, 60.5, 63.0, 62.0]
NEW = [63.5, 65.0, 62.5, 66.0, 64.5, 67.5, 65.0, 64.0, 66.5, 65.5]


class PassAtKAndPassHatK(unittest.TestCase):
    """Slide 10: n = 8 runs, c = 6 passes."""

    def test_slide_10(self):
        self.assertAlmostEqual(stats.pass_at_k(8, 6, 2), 0.96, places=2)
        self.assertAlmostEqual(stats.pass_hat_k(8, 6, 2), 0.54, places=2)
        self.assertAlmostEqual(stats.pass_hat_k(8, 6, 4), 0.21, places=2)

    def test_the_formulas_by_hand(self):
        # pass@3 with 2 of 10 passing: 1 - C(8,3)/C(10,3) = 1 - 56/120
        self.assertAlmostEqual(stats.pass_at_k(10, 2, 3), 1 - 56 / 120)
        # pass^3 with 9 of 10 passing: C(9,3)/C(10,3) = 84/120
        self.assertAlmostEqual(stats.pass_hat_k(10, 9, 3), 84 / 120)
        self.assertAlmostEqual(stats.pass_hat_k(10, 9, 3), comb(9, 3) / comb(10, 3))

    def test_pass_hat_k_is_never_pass_at_1_to_the_k(self):
        """Fails if someone writes p ** k: 0.75 ** 4 is 0.32, counting gives 0.21."""
        self.assertNotAlmostEqual(stats.pass_hat_k(8, 6, 4), (6 / 8) ** 4, places=2)
        self.assertNotAlmostEqual(stats.pass_hat_k(10, 9, 3), 0.9 ** 3, places=2)

    def test_edges(self):
        self.assertEqual(stats.pass_at_k(5, 5, 5), 1.0)
        self.assertEqual(stats.pass_at_k(5, 0, 3), 0.0)
        self.assertEqual(stats.pass_hat_k(5, 2, 3), 0.0)
        self.assertEqual(stats.pass_hat_k(3, 3, 3), 1.0)

    def test_k_and_c_out_of_range_are_refused(self):
        for bad in ((3, 2, 0), (3, 2, 4), (3, 4, 2), (3, -1, 2)):
            with self.assertRaises(ValueError):
                stats.pass_at_k(*bad)
            with self.assertRaises(ValueError):
                stats.pass_hat_k(*bad)

    def test_over_tasks(self):
        at, hat = stats.over_tasks({"a": (5, 3), "b": (5, 5), "c": (5, 0)}, 2)
        self.assertAlmostEqual(at, (0.9 + 1.0 + 0.0) / 3)
        self.assertAlmostEqual(hat, (0.3 + 1.0 + 0.0) / 3)


class Intervals(unittest.TestCase):
    def test_mean_ci_by_hand(self):
        # mean 65, s = 5, half-width 1.96 * 5 / sqrt(3)
        mean, low, high = stats.mean_ci([60, 65, 70])
        half = 1.96 * 5 / sqrt(3)
        self.assertAlmostEqual(mean, 65.0)
        self.assertAlmostEqual(low, 65 - half)
        self.assertAlmostEqual(high, 65 + half)

    def test_mean_ci_of_one_score_has_no_width(self):
        self.assertEqual(stats.mean_ci([4.0]), (4.0, 4.0, 4.0))
        with self.assertRaises(ValueError):
            stats.mean_ci([])

    def test_diff_ci_is_slide_19(self):
        gain, low, high = stats.diff_ci(NEW, OLD)
        self.assertAlmostEqual(gain, 3.0)
        se = sqrt(stats.spread(NEW) ** 2 / 10 + stats.spread(OLD) ** 2 / 10)
        self.assertAlmostEqual(low, 3.0 - 1.96 * se)
        self.assertAlmostEqual(high, 3.0 + 1.96 * se)
        self.assertEqual((gain, low, high), stats.interval(NEW, OLD))
        with self.assertRaises(ValueError):
            stats.diff_ci([], OLD)

    def test_slide_19_and_20_margins(self):
        self.assertAlmostEqual(stats.margin(1.5, 10, 1.5, 10), 1.31, places=2)
        m = stats.margin(6.0, 10, 6.0, 10)
        self.assertAlmostEqual(3 - m, -2.3, places=1)
        self.assertAlmostEqual(3 + m, 8.3, places=1)

    def test_pass_hat_k_ci_across_tasks_by_hand(self):
        per_task = [1.0, 1.0, 0.0, 0.5]
        mean, low, high = stats.pass_hat_k_ci(per_task)
        s = sqrt((0.375 ** 2 * 2 + 0.625 ** 2 + 0.125 ** 2) / 3)
        self.assertAlmostEqual(mean, 0.625)
        self.assertAlmostEqual(high - mean, 1.96 * s / sqrt(4))
        self.assertAlmostEqual(mean - low, 1.96 * s / sqrt(4))

    def test_pass_hat_k_ci_takes_rates_only(self):
        with self.assertRaises(ValueError):
            stats.pass_hat_k_ci([0.5, 80.0])
        with self.assertRaises(ValueError):
            stats.pass_hat_k_ci([])


class Sizing(unittest.TestCase):
    def test_sweeps_needed(self):
        # Activity 2: s = 1.5 for both arms and delta = 3: (2.25 + 2.25)(2.80/3)^2 = 3.92, so 4
        self.assertEqual(stats.sweeps_needed(1.5, 1.5, 3), 4)
        self.assertEqual(stats.sweeps_needed(0.0, 0.0, 3), 1)
        with self.assertRaises(ValueError):
            stats.sweeps_needed(1.5, 1.5, 0)

    def test_scale_sigma_by_hand(self):
        # a pilot of 5 tasks with spread 6, measured on 40: 6 * sqrt(5/40)
        self.assertAlmostEqual(stats.scale_sigma(6.0, 5, 40), 6 * sqrt(1 / 8))
        self.assertEqual(stats.scale_sigma(6.0, 5, 5), 6.0)
        for bad in ((6.0, 0, 40), (6.0, 5, 0), (-1.0, 5, 40)):
            with self.assertRaises(ValueError):
                stats.scale_sigma(*bad)

    def test_a_scaled_pilot_sizes_the_arms(self):
        sigma = stats.scale_sigma(6.0, 5, 40)                   # 2.12 points
        # (2 * 2.12^2)(2.80/3)^2 = 9 * 0.871 = 7.84, so 8 sweeps
        self.assertEqual(stats.sweeps_needed(sigma, sigma, 3), 8)

    def test_detectable_drop_by_hand(self):
        # the contract's case: two should-not-act tasks near 0.9 miss any drop under 84 points
        self.assertAlmostEqual(stats.detectable_drop(2, 0.9), 2.80 * sqrt(2 * 0.9 * 0.1 / 2))
        self.assertAlmostEqual(stats.detectable_drop(2, 0.9), 0.84)
        # eight tasks near 0.5 miss any drop under 70 points
        self.assertAlmostEqual(stats.detectable_drop(8, 0.5), 0.70)
        # five tasks, as the plan now has for should_not_act
        self.assertLess(stats.detectable_drop(5, 0.9), stats.detectable_drop(2, 0.9))
        for bad in ((0, 0.5), (4, 1.5), (4, -0.1)):
            with self.assertRaises(ValueError):
                stats.detectable_drop(*bad)


if __name__ == "__main__":
    unittest.main()
