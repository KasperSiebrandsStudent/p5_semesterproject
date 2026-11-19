"""Metrics for each part of the pipeline.

Retrieval (BM25, BGE-M3, RRF), from graded judgments (0-3):
    dcg@k     gain 2**rel - 1, discount log2(rank + 1)
    ndcg@k    dcg@k divided by the dcg@k of the best possible order of the
              judged programmes, so queries with many or few relevant
              programmes can be compared and averaged
    precision@k, recall@k, hit@k, mrr
              binary: a programme is relevant when its grade is at least
              `relevant_grade` (default 1)

Routing (FunctionGemma): route_score() compares one tool call with the
expected one, tool_confusion() counts tools over a test set.

Filters: constraint_satisfaction() checks the returned programmes against the
hard constraints of a question, so it needs no relevance judgments.

Answer: citation_metrics() compares the citations of an answer with the
programmes it was given and the relevant ones.

Faithfulness checker: roc_auc() measures how well a score (for example the
cosine of eval/semantics.py) separates faithful from unfaithful answers.
"""

import math
import re
from collections import Counter

from finetune.common import normalise


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

def _check_k(k):
    if k < 1:
        raise ValueError("k must be at least 1")


def _check_grades(grades):
    if any(float(grade) < 0 or float(grade) > 3 for grade in grades):
        raise ValueError("Relevance grades must be between 0 and 3.")


def dcg(relevances, k=10):
    """Calculate DCG@k from relevance grades in ranked order (grades 0–3)."""
    _check_k(k)
    grades = list(relevances)[:k]
    _check_grades(grades)
    return sum(
        (2 ** max(0, float(relevance)) - 1) / math.log2(rank + 1)
        for rank, relevance in enumerate(grades, start=1)
    )


def dcg_for_ranking(ranked_ids, judgments, k=10):
    """Calculate DCG@k for a ranked list of ids and {id: grade} judgments."""
    return dcg((judgments.get(identifier, 0) for identifier in ranked_ids), k=k)


def ndcg_for_ranking(ranked_ids, judgments, k=10):
    """DCG@k divided by the ideal DCG@k of the judged programmes; 0 when none is relevant."""
    _check_grades(judgments.values())
    ideal = dcg(sorted(judgments.values(), reverse=True), k=k)
    if ideal == 0:
        return 0.0
    return dcg_for_ranking(ranked_ids, judgments, k=k) / ideal


def _relevant(judgments, relevant_grade):
    return {uid for uid, grade in judgments.items() if float(grade) >= relevant_grade}


def precision_at_k(ranked_ids, judgments, k=10, relevant_grade=1):
    """Share of the first k positions that hold a relevant programme.

    Divides by k, so a list shorter than k is penalised for its empty places.
    """
    _check_k(k)
    relevant = _relevant(judgments, relevant_grade)
    return sum(uid in relevant for uid in list(ranked_ids)[:k]) / k


def recall_at_k(ranked_ids, judgments, k=10, relevant_grade=1):
    """Share of the relevant judged programmes found in the first k; 0 when none is relevant."""
    _check_k(k)
    relevant = _relevant(judgments, relevant_grade)
    if not relevant:
        return 0.0
    return len(relevant & set(list(ranked_ids)[:k])) / len(relevant)


def hit_at_k(ranked_ids, judgments, k=10, relevant_grade=1):
    """1.0 if any of the first k programmes is relevant, else 0.0."""
    _check_k(k)
    relevant = _relevant(judgments, relevant_grade)
    return float(any(uid in relevant for uid in list(ranked_ids)[:k]))


def reciprocal_rank(ranked_ids, judgments, k=10, relevant_grade=1):
    """1 / rank of the first relevant programme in the first k, 0.0 if there is none.

    The mean over queries is MRR; it suits known-item questions (a named title).
    """
    _check_k(k)
    relevant = _relevant(judgments, relevant_grade)
    for rank, uid in enumerate(list(ranked_ids)[:k], start=1):
        if uid in relevant:
            return 1.0 / rank
    return 0.0


def evaluate_rankings(rankings, judgments, k=10, relevant_grade=1):
    """Apply all registered metrics to each retrieval ranking."""
    metrics = {
        f"dcg@{k}": lambda ranking: dcg_for_ranking(ranking, judgments, k=k),
        f"ndcg@{k}": lambda ranking: ndcg_for_ranking(ranking, judgments, k=k),
        f"recall@{k}": lambda ranking: recall_at_k(ranking, judgments, k, relevant_grade),
        "mrr": lambda ranking: reciprocal_rank(ranking, judgments, k, relevant_grade),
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


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def _pairs(call):
    if not call:
        return set()
    return {(field, normalise(value)) for field, value in (call.get("arguments") or {}).items()}


def route_score(expected, got):
    """Compare one tool call with the expected call.

    parsed: the model produced a call at all. tool: it picked the right tool.
    exact: right tool and exactly the expected arguments. precision is low when
    the model fills fields the question did not ask for, recall when it misses
    fields. A missing call scores nothing, also where no arguments were expected.
    """
    if got is None:
        return {"parsed": False, "tool": False, "exact": False,
                "precision": 0.0, "recall": 0.0, "f1": 0.0}
    exp, out = _pairs(expected), _pairs(got)
    right_tool = got["name"] == expected["name"]
    hit = len(exp & out)
    precision = hit / len(out) if out else float(not exp)
    recall = hit / len(exp) if exp else float(not out)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"parsed": True, "tool": right_tool, "exact": right_tool and exp == out,
            "precision": precision, "recall": recall, "f1": f1}


def tool_confusion(pairs):
    """Count (expected tool, chosen tool) over (expected call, got call) pairs.

    A missing call is counted as the tool None.
    """
    return Counter((expected["name"], got["name"] if got else None) for expected, got in pairs)


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _number(value):
    """The first number in a value: 2010 for "2010-05-01", 45 for "45 min"."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _NUMBER.search(str(value or ""))
    return float(match.group()) if match else None


def _texts(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [normalise(item) for item in value if item is not None]
    return [normalise(value)]


def satisfies(programme, constraints):
    """True if one programme meets every constraint.

    `constraints` maps a programme field to a rule:
        "ard"                       the value (or one of a list) equals "ard"
        {"equals": "ard"}           the same
        {"contains": "drama"}       the value (or one of a list) contains "drama"
        {"min": 1991, "max": 2000}  the first number in the value is in range
    Text is compared without case. A missing value fails its constraint.
    """
    for field, rule in constraints.items():
        if not isinstance(rule, dict):
            rule = {"equals": rule}
        value = programme.get(field)
        texts = _texts(value)
        if "equals" in rule and normalise(rule["equals"]) not in texts:
            return False
        if "contains" in rule and not any(normalise(rule["contains"]) in text for text in texts):
            return False
        if "min" in rule or "max" in rule:
            number = _number(value)
            if number is None:
                return False
            if "min" in rule and number < float(rule["min"]):
                return False
            if "max" in rule and number > float(rule["max"]):
                return False
    return True


def constraint_satisfaction(programmes, constraints):
    """Share of the returned programmes that meet every constraint; None if none was returned."""
    programmes = list(programmes)
    if not programmes:
        return None
    return sum(satisfies(programme, constraints) for programme in programmes) / len(programmes)


# ---------------------------------------------------------------------------
# Answer
# ---------------------------------------------------------------------------

_CITATION = re.compile(r"\[([^\]]+)\]")


def citations(answer):
    """The distinct citations [uid] of an answer, in order of first use."""
    return list(dict.fromkeys(_CITATION.findall(answer or "")))


def citation_metrics(answer, context_ids, relevant_ids=None):
    """How the citations of an answer relate to its context and the relevant programmes.

    valid: share of the citations that point to a programme in the context
           (the rest are made up). None when nothing is cited.
    context_coverage: share of the context programmes that are cited.
    relevant_precision / relevant_recall: with relevant_ids, the share of the
           citations that are relevant, and of the relevant programmes in the
           context that are cited.
    """
    cited = set(citations(answer))
    context = set(context_ids)
    result = {
        "cited": len(cited),
        "valid": len(cited & context) / len(cited) if cited else None,
        "context_coverage": len(cited & context) / len(context) if context else None,
    }
    if relevant_ids is not None:
        relevant = set(relevant_ids)
        reachable = relevant & context
        result["relevant_precision"] = len(cited & relevant) / len(cited) if cited else None
        result["relevant_recall"] = len(cited & reachable) / len(reachable) if reachable else None
    return result


# ---------------------------------------------------------------------------
# Faithfulness checker
# ---------------------------------------------------------------------------

def roc_auc(scores, labels):
    """Chance that a random positive (label True) scores above a random negative.

    1.0 separates them perfectly, 0.5 is guessing. Ties count half. None when
    one of the classes is empty.
    """
    pairs = list(zip(scores, labels))
    positives = [float(score) for score, label in pairs if label]
    negatives = [float(score) for score, label in pairs if not label]
    if not positives or not negatives:
        return None
    wins = sum(
        1.0 if positive > negative else 0.5 if positive == negative else 0.0
        for positive in positives
        for negative in negatives
    )
    return wins / (len(positives) * len(negatives))


def mean(values):
    """Mean of the values that are not None; None if there are none."""
    values = [float(value) for value in values if value is not None]
    return sum(values) / len(values) if values else None
