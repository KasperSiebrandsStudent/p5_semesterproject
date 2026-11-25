"""Statistics for the benchmark tables.

    spread()        mean, median, min, max, p95 and standard deviation of times and counts
    bootstrap_ci()  95% confidence interval of a mean: 100 questions is not many, so every
                    score in the report should carry one
    mcnemar()       whether two setups differ on the same questions (paired right/wrong)
    weighted_kappa() how much two graders agree on 1-3 grades
"""

import math
import random
import statistics
from collections import Counter


def spread(values):
    """The spread of a list of numbers; None values are left out."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    p95 = values[min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)]
    return {"n": len(values), "mean": round(statistics.mean(values), 4), "median": round(statistics.median(values), 4),
            "min": round(values[0], 4), "max": round(values[-1], 4), "p95": round(p95, 4),
            "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0}


def bootstrap_ci(values, samples=1000, seed=7):
    """95% interval of the mean, by resampling the values with replacement (fixed seed: same result every time)."""
    values = [float(v) for v in values if v is not None]
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.mean(rng.choices(values, k=len(values))) for _ in range(samples))
    return [round(means[int(0.025 * samples)], 4), round(means[int(0.975 * samples) - 1], 4)]


def mcnemar(pairs):
    """Exact McNemar test on paired outcomes [(a_right, b_right), ...].

    Only the questions where the two disagree count: b = A right and B wrong,
    c = A wrong and B right. p is the two-sided binomial probability of a split
    at least this uneven if A and B were equally good. p < 0.05: a real difference.
    """
    pairs = [(bool(a), bool(b)) for a, b in pairs if a is not None and b is not None]
    a_only = sum(a and not b for a, b in pairs)
    b_only = sum(b and not a for a, b in pairs)
    n = a_only + b_only
    p = 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(min(a_only, b_only) + 1)) / 2 ** n)
    return {"pairs": len(pairs), "only_first_right": a_only, "only_second_right": b_only, "p_value": round(p, 4)}


def weighted_kappa(first, second, grades=(1, 2, 3)):
    """Quadratic weighted Cohen's kappa of two graders' grades on the same items.

    1.0 full agreement, 0 no better than chance. Near misses (1 vs 2) count
    less against agreement than 1 vs 3. None with fewer than two pairs or
    when nobody varied (then agreement says nothing).
    """
    pairs = list(zip(first, second))
    if len(pairs) < 2:
        return None
    n, size = len(pairs), len(grades)
    def weight(a, b):
        return (a - b) ** 2 / (size - 1) ** 2
    observed = sum(weight(a, b) for a, b in pairs) / n
    left, right = Counter(first), Counter(second)
    expected = sum(left[a] * right[b] * weight(a, b) for a in grades for b in grades) / (n * n)
    return None if expected == 0 else round(1 - observed / expected, 4)
