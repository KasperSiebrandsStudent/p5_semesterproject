"""Ranking metrics used by retrieval evaluation and its dashboard.

DCG uses graded relevance and logarithmic discount:
    gain(rel) = 2**rel - 1
    discount(rank) = log2(rank + 1)
"""

import math


def dcg(relevances, k=10):
    """Calculate DCG@k from relevance grades in ranked order (grades 0–3)."""
    if k < 1:
        raise ValueError("k must be at least 1")
    grades = list(relevances)[:k]
    if any(float(grade) < 0 or float(grade) > 3 for grade in grades):
        raise ValueError("Relevance grades must be between 0 and 3.")
    return sum(
        (2 ** max(0, float(relevance)) - 1) / math.log2(rank + 1)
        for rank, relevance in enumerate(grades, start=1)
    )


def dcg_for_ranking(ranked_ids, judgments, k=10):
    """Calculate DCG@k for a ranked list of ids and {id: grade} judgments."""
    return dcg((judgments.get(identifier, 0) for identifier in ranked_ids), k=k)


def evaluate_rankings(rankings, judgments, k=10):
    """Apply all registered metrics to each retrieval ranking."""
    metrics = {
        f"dcg@{k}": lambda ranking: dcg_for_ranking(ranking, judgments, k=k),
    }
    return {
        metric_name: {
            method: round(metric(ranked_ids), 6)
            for method, ranked_ids in rankings.items()
        }
        for metric_name, metric in metrics.items()
    }


def aggregate_evaluations(evaluations):
    """Mean each stored metric over the queries that have been judged."""
    totals = {}
    counts = {}
    for evaluation in evaluations:
        for metric_name, method_scores in evaluation.get("metrics", {}).items():
            for method, score in method_scores.items():
                totals.setdefault(metric_name, {}).setdefault(method, 0.0)
                counts.setdefault(metric_name, {}).setdefault(method, 0)
                totals[metric_name][method] += float(score)
                counts[metric_name][method] += 1
    return {
        metric_name: {
            method: round(value / counts[metric_name][method], 6)
            for method, value in methods.items()
        }
        for metric_name, methods in totals.items()
    }
