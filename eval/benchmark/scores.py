"""Score one run against what its CSV row expected.

Every function takes the case (cases.py) and the observation (run.py) and
returns a flat dict. A score is None when the row did not ask for it, so the
summary only averages what was checked.
"""

import re
from decimal import Decimal

from eval.benchmark.language import detect, reply_language_ok
from eval.metrics import dcg


def norm(value):
    """Normalize canonical numbers and case while preserving comparison operators."""
    text = " ".join(str(value).strip().casefold().split())
    number = re.fullmatch(r"(>=|<=|>|<)?\s*(\d+(?:[.,]\d+)?)", text)
    if number:
        operator = number.group(1) or ""
        value = Decimal(number.group(2).replace(",", "."))
        return operator + format(value.normalize(), "f")
    return text


def words(text):
    return set(re.findall(r"\w+", str(text or "").casefold()))


def f1(precision, recall):
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


# ---------------------------------------------------------------------------
# Routing: did the router pick the right tool, words and filters?
# ---------------------------------------------------------------------------

def score_route(case, observation):
    route = observation.get("route") or {}
    scores = {"tool": route.get("tool"),
              "tool_ok": None if case["expected_tool"] is None else route.get("tool") == case["expected_tool"]}

    # search words: exact set of words, and F1 for a partly right query
    if case["expected_query"] is None:
        scores.update(query_exact=None, query_f1=None)
    else:
        wanted, got = words(case["expected_query"]), words(route.get("query"))
        hit = len(wanted & got)
        scores.update(query_exact=wanted == got,
                      query_f1=(2 * hit / (len(wanted) + len(got))) if wanted or got else 1.0)

    # filters: each field=value pair is right or wrong
    expected = case["expected_filters"]
    if expected is None:
        scores.update(filters_exact=None, filters_precision=None, filters_recall=None, filters_f1=None,
                      filters_missing=None, filters_extra=None)
    else:
        given = {k: v for k, v in (route.get("filters") or {}).items() if v not in (None, "", [])}
        want = {(k, norm(v)) for k, v in expected.items()}
        got = {(k, norm(v)) for k, v in given.items()}
        hit = len(want & got)
        precision = hit / len(got) if got else float(not want)
        recall = hit / len(want) if want else float(not got)
        scores.update(filters_exact=want == got, filters_precision=precision, filters_recall=recall,
                      filters_f1=f1(precision, recall),
                      filters_missing=sorted(f"{k}={v}" for k, v in want - got),
                      filters_extra=sorted(f"{k}={v}" for k, v in got - want))
    return scores


# ---------------------------------------------------------------------------
# Search: were the expected programmes found, and how high?
# ---------------------------------------------------------------------------

def judged_titles(titles, expected, k):
    """Credit each expected title once, without removing repeated ranking positions.

    One result gets one label: highest grade, then longest matching label.
    A repeated match to that label gets zero gain, not a second label's credit.
    These are title-label judgments, not exhaustive programme-ID judgments.
    """
    gains, credited = [], set()
    for title in titles[:k]:
        title = str(title or "").casefold()
        candidates = [wanted for wanted in expected if wanted.casefold() in title]
        wanted = max(candidates, key=lambda name: (expected[name], len(name), name.casefold())) if candidates else None
        gain = expected[wanted] if wanted is not None and wanted not in credited else 0
        gains.append(gain)
        if wanted is not None:
            credited.add(wanted)
    return gains, credited


def ranking_scores(titles, expected, k):
    """nDCG@k, Recall@k and reciprocal rank of a ranked list of titles against the graded expected titles."""
    gains, credited = judged_titles(titles, expected, k)
    ideal = dcg(sorted(expected.values(), reverse=True), k)
    relevant = [wanted for wanted, grade in expected.items() if grade > 0]
    found = [wanted for wanted in relevant if wanted in credited]
    first = next((rank for rank, gain in enumerate(gains, start=1) if gain > 0), None)
    return {"precision": sum(gain > 0 for gain in gains) / k,
            "hit": float(first is not None),
            "ndcg": dcg(gains, k) / ideal if ideal else None,
            "recall": len(found) / len(relevant) if relevant else None,
            "reciprocal_rank": 1 / first if first else 0.0,
            "first_rank": first}


def score_search(case, observation, depth=10):
    """Two views of the search, against expected_titles:

    found_*    the programmes given to the answer (after the final cut)
    ranking_*  the fused top list before the cut, at a fixed depth, so limits can be compared
    shown      share of the expected titles the user saw as cards
    """
    expected = case["expected_titles"]
    found = [p["title"] for p in observation.get("found") or []]
    shown = [p["title"] for p in observation.get("shown") or []]
    ranking = [row.get("title") for row in observation.get("ranking") or []]
    scores = {"requirements_share": observation.get("requirements_share")}
    if not expected:
        for prefix in ("found", "ranking"):
            scores.update({f"{prefix}_{key}": None for key in ("ndcg", "precision", "hit", "recall", "reciprocal_rank", "first_rank")})
        scores.update(titles_shown=None, titles_missing=None)
        return scores

    for prefix, titles, k in (("found", found, max(len(found), 1)), ("ranking", ranking, depth)):
        scores.update({f"{prefix}_{key}": value for key, value in ranking_scores(titles, expected, k).items()})
    relevant = [wanted for wanted, grade in expected.items() if grade > 0]
    _, shown_labels = judged_titles(shown, expected, len(shown))
    _, found_labels = judged_titles(found, expected, len(found))
    scores["titles_shown"] = (sum(w in shown_labels for w in relevant) / len(relevant)) if relevant else None
    scores["titles_missing"] = [w for w in relevant if w not in found_labels]
    return scores


# ---------------------------------------------------------------------------
# Answer: content, citations, no-results behaviour, explanations
# ---------------------------------------------------------------------------

RANK_CLAIM = re.compile(r"(?:#|number\s+|nummer\s+|nr\.?\s*|n[uú]mero\s+)(\d+)", re.IGNORECASE)


def score_answer(case, observation, history_reply=None, similarity=None):
    """The answer against the row, and two checks that need no reference answer.

    no_results_ok        for a row marked expected_no_results: the answer cites no programme
    explanation_grounded for a question about earlier results (it went to the direct answer
                         with search details in the history): the share of rank claims in the
                         answer ("#3", "number 2") that the search details contain
    reply_language_ok    the answer is in the chosen reply language, or the question's language
                         when none was chosen (eval/benchmark/language.py); None when unclear
    """
    answer = observation.get("answer") or ""
    text = answer.casefold()
    must = case["answer_must_contain"]
    citations = observation.get("citations") or {}

    scores = {
        "must_contain": sum(item.casefold() in text for item in must) / len(must) if must else None,
        "must_contain_missing": [item for item in must if item.casefold() not in text] if must else None,
        "expected_answer_similarity": similarity,
        "citations_valid": citations.get("valid"),
        "cited": citations.get("cited"),
        "question_answer_similarity": observation.get("question_answer_similarity"),
        "answer_programmes_similarity": observation.get("answer_programmes_similarity"),
        "no_results_ok": None,
        "explanation_grounded": None,
        "reply_language": detect(answer),
        "reply_language_ok": reply_language_ok(case, answer),
    }
    if case["expected_no_results"]:
        scores["no_results_ok"] = not (citations.get("cited") or observation.get("shown"))

    details = history_reply if history_reply and "[Search details" in history_reply else None
    if details and observation.get("path") == "direct_answer":
        claims = RANK_CLAIM.findall(answer)
        known = set(re.findall(r"#(\d+)", details)) | set(re.findall(r"^(\d+)\.", details, re.MULTILINE))
        scores["explanation_grounded"] = (sum(claim in known for claim in claims) / len(claims)) if claims else None
    return scores


def score(case, observation, history_reply=None, similarity=None):
    """All scores of one run, flat."""
    return {**score_route(case, observation), **score_search(case, observation),
            **score_answer(case, observation, history_reply, similarity)}
