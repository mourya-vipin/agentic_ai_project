"""The statistics of a result for the release gate (final submission, Part 1, task 3).
Owner: Shruti Tewaney. Slide numbers are Lecture 7's.

Reused from Shruti Tewaney's Assignment 7 (shruti072003/agentic-ai-assignment7, eval/stats.py):
pass_at_k, pass_hat_k, over_tasks, spread, margin, interval and sweeps_needed, unchanged.
Added here, under the names the team's contract (F3.2) gives them: mean_ci, diff_ci,
pass_hat_k_ci, scale_sigma and detectable_drop.

    pass_at_k(8, 6, 2)             # about 0.96: at least one of 2 picked runs passed (slide 10)
    pass_hat_k(8, 6, 2)            # about 0.54: both passed; never pass@1 ** k
    mean_ci([60, 65, 70])          # (mean, low, high): mean +/- 1.96 s / sqrt(n)
    diff_ci(after, before)         # (gain, low, high): gain +/- 1.96 sqrt(s1^2/n1 + s2^2/n2) (slide 19)
    pass_hat_k_ci(per_task)        # pass^k across test tasks: mean +/- 1.96 s / sqrt(m)
    sweeps_needed(5, 5, 4)         # n >= (sa^2 + sb^2)(2.80 / delta)^2
    scale_sigma(6.0, 5, 40)        # the pilot's spread for a set of 40 tasks: 6 sqrt(5 / 40)
    detectable_drop(8, 0.5)        # 0.70: eight tasks near p = 0.5 miss any drop under 70 points

Every value is in the units it is given in: a score on 0 to 100 stays on 0 to 100, and a pass
rate on 0 to 1 stays on 0 to 1. detectable_drop works on a rate, so it returns a fraction of 1.
"""

from __future__ import annotations

from math import ceil, comb, sqrt

Z95 = 1.96        # 95% of a bell curve lies within 1.96 SE of its middle (slide 17)
POWER_Z = 2.80    # 1.96 + 0.84: 95% confidence and 80% power (Activity 2)


def pass_at_k(n: int, c: int, k: int) -> float:
    """The chance that at least one of k runs picked from n passed, when c of the n
    passed: 1 - C(n - c, k) / C(n, k) (slide 10). k is at most n."""
    if not 0 < k <= n:
        raise ValueError(f"k must be 1 to n ({n}), not {k}")
    if not 0 <= c <= n:
        raise ValueError(f"c must be 0 to n ({n}), not {c}")
    # C(n - c, k) is 0 when fewer than k runs failed: then every pick holds a pass.
    return 1.0 - comb(n - c, k) / comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """The chance that all k runs picked from n passed, when c of the n passed:
    C(c, k) / C(n, k) (slide 10). Never pass@1 to the kth power."""
    if not 0 < k <= n:
        raise ValueError(f"k must be 1 to n ({n}), not {k}")
    if not 0 <= c <= n:
        raise ValueError(f"c must be 0 to n ({n}), not {c}")
    # Counting, never pass@1 ** k: C(c, k) is 0 when fewer than k runs passed.
    return comb(c, k) / comb(n, k)


def over_tasks(counts: dict[str, tuple[int, int]], k: int) -> tuple[float, float]:
    """pass@k and pass^k averaged over tasks, from each task's (n, c)."""
    if not counts:
        return 0.0, 0.0
    at = [pass_at_k(int(n), int(c), k) for n, c in counts.values()]
    hat = [pass_hat_k(int(n), int(c), k) for n, c in counts.values()]
    return sum(at) / len(at), sum(hat) / len(hat)


def spread(values: list[float]) -> float:
    """The SD of the values: sqrt(sum((v - average)^2) / (n - 1)) (slide 17); 0.0 for
    a single value."""
    values = [float(v) for v in values]
    if len(values) < 2:
        return 0.0
    average = sum(values) / len(values)
    return sqrt(sum((v - average) ** 2 for v in values) / (len(values) - 1))


def margin(s_first: float, n_first: int, s_second: float, n_second: int) -> float:
    """Slide 19's margin from two arms' spreads and sweep counts: 1.96 x the SE of the
    difference, where each arm's SE is s / sqrt(n) and the difference's is
    sqrt(SE_first^2 + SE_second^2). margin(1.5, 10, 1.5, 10) is about 1.31."""
    se_first = s_first / sqrt(n_first)
    se_second = s_second / sqrt(n_second)
    return Z95 * sqrt(se_first ** 2 + se_second ** 2)


def interval(first: list[float], second: list[float]) -> tuple[float, float, float]:
    """Slide 19's four steps for two arms' sweep values: the gain, the average of
    `first` minus the average of `second`, and the low and high ends of its 95%
    interval. The SE of each average is s / sqrt(n); the SE of the difference is
    sqrt(SE_first^2 + SE_second^2); the interval is the gain +/- 1.96 x that SE."""
    first, second = [float(v) for v in first], [float(v) for v in second]
    gain = sum(first) / len(first) - sum(second) / len(second)
    m = margin(spread(first), len(first), spread(second), len(second))
    return gain, gain - m, gain + m


def sweeps_needed(s_a: float, s_b: float, delta: float) -> int:
    """Activity 2's arithmetic: the smallest whole n with
    n >= (s_a^2 + s_b^2) x (2.80 / delta)^2 (Part C, task 4)."""
    if delta <= 0:
        raise ValueError("delta, the smallest gain you would act on, must be positive")
    need = (s_a ** 2 + s_b ** 2) * (POWER_Z / delta) ** 2
    # The small tolerance keeps a value such as 4.0000000001, float noise, at 4.
    return max(1, ceil(need - 1e-9))


# -- added for the final submission (contract F3.2) ---------------------------------------

def mean_ci(scores: list[float]) -> tuple[float, float, float]:
    """One configuration's mean and its 95% interval: mean +/- 1.96 x s / sqrt(n), with s the
    spread of the scores (slide 17). With one score the interval has no width, so (v, v, v)."""
    scores = [float(v) for v in scores]
    if not scores:
        raise ValueError("mean_ci needs at least one score")
    mean = sum(scores) / len(scores)
    half = Z95 * spread(scores) / sqrt(len(scores))
    return mean, mean - half, mean + half


def diff_ci(a: list[float], b: list[float]) -> tuple[float, float, float]:
    """The gain of `a` over `b` and its 95% interval: (mean a - mean b) +/- 1.96 x
    sqrt(s_a^2/n_a + s_b^2/n_b) (slide 19). The same as Assignment 7's interval()."""
    if not a or not b:
        raise ValueError("diff_ci needs at least one score in each arm")
    return interval(a, b)


def pass_hat_k_ci(per_task: list[float]) -> tuple[float, float, float]:
    """pass^k across the test tasks and its 95% interval: each task's pass^k, then their mean
    +/- 1.96 x s / sqrt(m), with m the number of tasks and s their spread. Report the spread
    beside the threshold it is judged against."""
    if not per_task:
        raise ValueError("pass_hat_k_ci needs at least one task's pass^k")
    for v in per_task:
        if not 0.0 <= float(v) <= 1.0:
            raise ValueError(f"a task's pass^k is 0 to 1, not {v}")
    return mean_ci(per_task)


def scale_sigma(sigma: float, pilot_tasks: int, measured_tasks: int) -> float:
    """The pilot's spread scaled to the measured set: a mean over more tasks spreads less, by
    sqrt(pilot tasks / measured tasks). The pilot's sweeps scored a set of pilot_tasks."""
    if pilot_tasks <= 0 or measured_tasks <= 0:
        raise ValueError("both task counts must be positive")
    if sigma < 0:
        raise ValueError("a spread is never negative")
    return sigma * sqrt(pilot_tasks / measured_tasks)


def detectable_drop(m: int, p: float) -> float:
    """The smallest drop in a stratum's pass rate that m tasks can detect, at 95% confidence and
    80% power, when the rate is near p: 2.80 x sqrt(2 p (1 - p) / m). A fraction of 1:
    detectable_drop(2, 0.9) is about 0.84, so two tasks miss any drop under 84 points."""
    if m <= 0:
        raise ValueError("a stratum needs at least one task")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"p is a pass rate, 0 to 1, not {p}")
    return POWER_Z * sqrt(2 * p * (1 - p) / m)
