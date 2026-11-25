"""Grading benchmark answers by hand: 1 good, 2 partly, 3 bad, or "can't assess".

The grading page (http://127.0.0.1:8765/grade, ui/static/grade.js) shows one
answer of a benchmark run at a time, with the full text the answer model was
given. A grader clicks a grade for each criterion and for each programme the
answer was given, or "Can't assess" when the information to judge is missing:
missing data is never forced into a good or bad grade. This module loads the
runs, stores the grades and summarizes them.

    python -m eval.benchmark.grading eval/results/benchmark_<time>.json   # print and save the summary

Each grader's grades are a file of their own, so two people never overwrite
each other:

    eval/results/grades/benchmark_<time>/<grader>.json

The summary (also saved as benchmark_<time>_grades.json next to the results):

    per variant      per criterion: how many were graded, how many could not be assessed,
                     the mean grade and the share of each grade (can't assess left out);
                     and the human nDCG and precision of the programmes given to the answer.
                     That nDCG is the order among the programmes the graders judged: it
                     does not show whether the search missed other relevant programmes.
    agreement        for answers graded by two people or more: exact agreement and
                     quadratic weighted Cohen's kappa, per criterion
    similarity       how well each automatic similarity score separates the answers
                     graded 1 for "correct" from the rest (ROC AUC)
    failures         the failure categories chosen for answers graded 2 or 3
"""

import argparse
import json
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

from config import load_yaml, project_path
from eval.metrics import dcg, roc_auc

GRADES = (1, 2, 3)
NA = "na"  # can't assess: the information needed to judge is missing

SCALE = [{"value": 1, "label": "1"}, {"value": 2, "label": "2"}, {"value": 3, "label": "3"}]
CANT_ASSESS = {"value": NA, "label": "Can't assess"}

# what the grader judges for every answer; "when" limits a criterion to some rows.
# Every criterion also offers "Can't assess".
CRITERIA = [
    {"key": "correct", "label": "Correct", "options": SCALE,
     "help": "Are the facts true (titles, years, lengths, languages, times)? 1: all right. "
             "2: a small error or a guess. 3: wrong or invented facts."},
    {"key": "supported", "label": "Supported by the sources",
     "options": [{"value": 1, "label": "Supported"}, {"value": 3, "label": "Not supported"}],
     "help": "Can every factual claim be found in what the model was given (the source text on this page)? "
             "Not supported: at least one claim is not there, even if it happens to be true. "
             "Can't assess: the model was given no sources, e.g. small talk."},
    {"key": "relevant", "label": "Relevant", "options": SCALE,
     "help": "1: gives what the question asked for. 2: partly, or with noise. "
             "3: off topic, ignores a requirement, or recommends something when nothing fits."},
    {"key": "language", "label": "Reply language",
     "options": [{"value": 1, "label": "Right language"}, {"value": 3, "label": "Wrong language"}],
     "help": "Is the answer in the language it should be in (shown above)? Titles and names in "
             "their original language do not count against it."},
    {"key": "clear", "label": "Clear", "options": SCALE,
     "help": "1: short and easy to follow. 2: understandable but clumsy or too long. 3: hard to understand."},
    {"key": "explanation", "label": "Explanation", "when": "result", "options": SCALE,
     "help": "Only for a question about earlier results. 1: the reason matches the search details. "
             "2: vague or partly right. 3: invents a reason or gets the order wrong."},
]
CRITERION_KEYS = [criterion["key"] for criterion in CRITERIA]
ALLOWED = {c["key"]: {option["value"] for option in c["options"]} | {NA} for c in CRITERIA}

PROGRAMME_HELP = ("1: fits the question. 2: partly fits (right topic, misses a requirement). "
                  "3: does not fit. Can't assess: the source text lacks what you need to judge it.")

# names for the reply language shown to the grader
LANGUAGE_NAMES = {"da": "Danish", "en": "English", "de": "German", "ca": "Catalan"}

# where it first went wrong, for answers graded 2 or 3
FAILURES = ["routing", "filter", "search words", "synonym or translation", "title not found",
            "ranking", "missing metadata", "invented facts", "language", "live TV time", "other"]

SIMILARITIES = ("expected_answer_similarity", "question_answer_similarity", "answer_programmes_similarity")

RESULT_FILE = re.compile(r"benchmark_[\w.+-]{1,60}\.json")
GRADER = re.compile(r"[\w -]{1,40}")


def results_folder():
    return project_path(load_yaml("eval.yaml")["results_dir"])


# ---------------------------------------------------------------------------
# Files: which runs exist, and where each grader's grades are kept
# ---------------------------------------------------------------------------

def result_files(folder=None):
    """The benchmark results that can be graded, newest first."""
    folder = Path(folder or results_folder())
    files = sorted(folder.glob("benchmark_*.json"), reverse=True)
    return [path for path in files if RESULT_FILE.fullmatch(path.name) and not path.stem.endswith("_grades")]


def result_path(name, folder=None):
    """The results file of that name, or ValueError. Only plain names in the results folder."""
    folder = Path(folder or results_folder())
    if not isinstance(name, str) or not RESULT_FILE.fullmatch(name) or name.endswith("_grades.json"):
        raise ValueError("Unknown results file.")
    path = folder / name
    if not path.is_file():
        raise ValueError("Unknown results file.")
    return path


def grader_name(name):
    """A grader's name as stored: trimmed and lower case, or ValueError."""
    name = " ".join(str(name or "").split()).casefold()
    if not GRADER.fullmatch(name):
        raise ValueError("Write your name (letters, digits, spaces; up to 40).")
    return name


def grades_path(result, grader):
    return Path(result).parent / "grades" / Path(result).stem / f"{grader.replace(' ', '_')}.json"


def read_grades(result, grader):
    path = grades_path(result, grader)
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("grades", {})


def all_grades(result):
    """{grader: {key: grade}} for every grader of that results file."""
    folder = Path(result).parent / "grades" / Path(result).stem
    graders = {}
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = json.loads(path.read_text(encoding="utf-8"))
        graders[data.get("grader") or path.stem] = data.get("grades", {})
    return graders


# ---------------------------------------------------------------------------
# The items to grade
# ---------------------------------------------------------------------------

def run_key(run):
    return f"{run.get('variant')}|{run.get('id')}|{run.get('repeat', 1)}"


def criteria_for(run):
    """The criteria that apply to this run."""
    return [c["key"] for c in CRITERIA if c.get("when") is None or c["when"] == run.get("category")]


def reply_language(run):
    """The language the answer should be in, and why."""
    if run.get("response_language"):
        code, why = run["response_language"], "chosen as reply language in the chat"
    elif run.get("language"):
        code, why = run["language"], "no reply language chosen, so the language of the question"
    else:
        return None
    return {"code": code, "name": LANGUAGE_NAMES.get(code, code), "why": why}


def split_context(context):
    """The text the answer model got, as (lead text, {uid: that programme's block})."""
    if not context:
        return None, {}
    lead, blocks = context, {}
    parts = re.split(r"(?m)^(?=- \[)", context)
    if len(parts) > 1:
        lead = parts[0].strip() or None
        for part in parts[1:]:
            uid = re.match(r"- \[([^\]]+)\]", part)
            if uid:
                blocks[uid.group(1)] = part.rstrip()
    return lead, blocks


def earlier_turns(runs, run):
    """The questions and answers before this one in the same chat (same variant and repeat)."""
    if not run.get("conversation"):
        return []
    same = [other for other in runs
            if other.get("conversation") == run.get("conversation") and other.get("variant") == run.get("variant")
            and other.get("repeat") == run.get("repeat") and (other.get("turn") or 0) < (run.get("turn") or 0)]
    return [{"question": other.get("question"), "answer": other.get("answer")}
            for other in sorted(same, key=lambda other: other.get("turn") or 0)]


def items(result, grader):
    """Every run of the file as something to grade, in an order of the grader's own.

    The order is shuffled per grader (the same each time), so answers of one
    setup do not come in a block and two graders do not see the same sequence.
    The variant is sent along, and the page hides it until the grader asks.
    """
    report = json.loads(Path(result).read_text(encoding="utf-8"))
    runs = report.get("runs") or []
    order = list(range(len(runs)))
    random.Random(f"{Path(result).name}|{grader}").shuffle(order)
    listed = []
    for position in order:
        run = runs[position]
        lead, blocks = split_context(run.get("context"))
        found = [dict(p, source_text=blocks.get(str(p.get("uid")))) for p in run.get("found") or []]
        listed.append({
            "key": run_key(run), "variant": run.get("variant"), "id": run.get("id"),
            "question": run.get("question"), "language": run.get("language"), "category": run.get("category"),
            "turn": run.get("turn"), "earlier": earlier_turns(runs, run),
            "answer": run.get("answer") or "", "error": run.get("error"),
            "route": run.get("route") or {}, "path": run.get("path"),
            "reply_language": reply_language(run),
            # what the model was given: for a search the programmes' blocks (in found) with this
            # lead text; for a direct answer in a chat, the earlier answer and its search details
            "context": lead, "has_context": run.get("context") is not None,
            "found": found, "shown": [p.get("uid") for p in run.get("shown") or []],
            "criteria": criteria_for(run),
            "notes": run.get("notes"),
            "automatic": {key: run.get(key) for key in (
                "tool_ok", "filters_exact", "found_ndcg", "must_contain", "citations_valid",
                "no_results_ok", "explanation_grounded", *SIMILARITIES, "total_seconds")},
        })
    return {"file": Path(result).name, "created": (report.get("meta") or {}).get("created"),
            "grader": grader, "items": listed, "grades": read_grades(result, grader),
            "criteria": CRITERIA, "programme_help": PROGRAMME_HELP, "failures": FAILURES}


# ---------------------------------------------------------------------------
# Saving one grade
# ---------------------------------------------------------------------------

def clean_grade(grade, item):
    """The grade of one answer, checked against what may be graded for it."""
    if not isinstance(grade, dict):
        raise ValueError("A grade must be an object.")

    def checked(value, allowed):
        if isinstance(value, bool) or value not in allowed:
            raise ValueError("Grades are 1, 2, 3 or can't assess, as offered for that row.")
        return value

    criteria = grade.get("criteria") or {}
    programmes = grade.get("programmes") or {}
    if not isinstance(criteria, dict) or not isinstance(programmes, dict):
        raise ValueError("Grades must be objects.")
    allowed = set(item["criteria"])
    uids = {str(p.get("uid")) for p in item["found"]}
    if set(criteria) - allowed or set(programmes) - uids:
        raise ValueError("That criterion or programme is not part of this answer.")
    failure = grade.get("failure") or None
    if failure is not None and failure not in FAILURES:
        raise ValueError("Unknown failure category.")
    note = str(grade.get("note") or "")[:500]
    return {
        "criteria": {key: checked(value, ALLOWED[key]) for key, value in criteria.items() if value is not None},
        "programmes": {uid: checked(value, set(GRADES) | {NA}) for uid, value in programmes.items()
                       if value is not None},
        "failure": failure, "note": note,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def save_grade(result, grader, key, grade):
    """Store one answer's grade in the grader's file; returns how many answers that grader has graded."""
    known = {item["key"]: item for item in items(result, grader)["items"]}
    if key not in known:
        raise ValueError("Unknown answer.")
    grades = read_grades(result, grader)
    grades[key] = clean_grade(grade, known[key])
    path = grades_path(result, grader)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"file": Path(result).name, "grader": grader, "grades": grades},
                               indent=2, ensure_ascii=False), encoding="utf-8")
    return {"saved": key, "graded": sum(bool(g.get("criteria") or g.get("programmes")) for g in grades.values())}


# ---------------------------------------------------------------------------
# The summary
# ---------------------------------------------------------------------------

def weighted_kappa(first, second):
    """Quadratic weighted Cohen's kappa of two graders' 1-3 grades on the same answers.

    1.0 full agreement, 0 no better than chance. Near misses (1 vs 2) count
    less against agreement than 1 vs 3. None with fewer than two pairs or
    when nobody varied (then agreement says nothing).
    """
    pairs = list(zip(first, second))
    if len(pairs) < 2:
        return None
    n, size = len(pairs), len(GRADES)
    weight = lambda a, b: (a - b) ** 2 / (size - 1) ** 2  # noqa: E731
    observed = sum(weight(a, b) for a, b in pairs) / n
    left, right = Counter(first), Counter(second)
    expected = sum(left[a] * right[b] * weight(a, b) for a in GRADES for b in GRADES) / (n * n)
    return None if expected == 0 else round(1 - observed / expected, 4)


def human_ranking(found, programmes):
    """nDCG and precision of the programmes given to the answer, from the grader's 1-3.

    Gain: 1 -> 2, 2 -> 1, 3 -> 0; "can't assess" is left out. The ideal is the
    same graded programmes in the best order, so this is the ranking among the
    judged programmes only: it cannot show programmes the search missed.
    """
    grades = [programmes.get(str(p.get("uid"))) for p in found]
    gains = [3 - grade for grade in grades if grade in GRADES]
    if not gains:
        return None, None
    ideal = dcg(sorted(gains, reverse=True), len(gains))
    ndcg = dcg(gains, len(gains)) / ideal if ideal else 0.0
    return ndcg, sum(gain > 0 for gain in gains) / len(gains)


def average(values):
    values = [value for value in values if value is not None]
    return round(sum(values) / len(values), 4) if values else None


def summarize(result):
    report = json.loads(Path(result).read_text(encoding="utf-8"))
    runs = {run_key(run): run for run in report.get("runs") or []}
    graders = all_grades(result)

    # every grade, one row per grader and answer
    rows = [(grader, key, grade) for grader, grades in graders.items()
            for key, grade in grades.items() if key in runs]

    per_variant = defaultdict(lambda: {"answers": set(), "criteria": defaultdict(list), "ndcg": [],
                                       "precision": [], "failures": Counter()})
    for grader, key, grade in rows:
        run = runs[key]
        bucket = per_variant[run.get("variant")]
        bucket["answers"].add(key)
        for criterion, value in (grade.get("criteria") or {}).items():
            bucket["criteria"][criterion].append(value)
        ndcg, precision = human_ranking(run.get("found") or [], grade.get("programmes") or {})
        bucket["ndcg"].append(ndcg)
        bucket["precision"].append(precision)
        if grade.get("failure"):
            bucket["failures"][grade["failure"]] += 1

    variants = []
    for variant, bucket in sorted(per_variant.items()):
        criteria = {}
        for criterion in CRITERION_KEYS:
            given = bucket["criteria"].get(criterion) or []
            values = [value for value in given if value != NA]  # can't assess is counted, not averaged
            criteria[criterion] = {
                "n": len(values), "cant_assess": len(given) - len(values), "mean": average(values),
                **{f"share_{g}": round(values.count(g) / len(values), 4) if values else None for g in GRADES}}
        variants.append({"variant": variant, "answers": len(bucket["answers"]), "grades": sum(
            1 for _, key, _ in rows if runs[key].get("variant") == variant),
            "criteria": criteria, "human_ndcg": average(bucket["ndcg"]),
            "human_precision": average(bucket["precision"]), "failures": dict(bucket["failures"].most_common())})

    # agreement between every two graders on the answers both graded
    agreement = {}
    for criterion in CRITERION_KEYS + ["programmes"]:
        kappas, same, total = [], 0, 0
        for a, b in combinations(sorted(graders), 2):
            first, second = [], []
            for key in set(graders[a]) & set(graders[b]):
                if criterion == "programmes":
                    left, right = graders[a][key].get("programmes") or {}, graders[b][key].get("programmes") or {}
                    for uid in set(left) & set(right):
                        if left[uid] in GRADES and right[uid] in GRADES:
                            first.append(left[uid])
                            second.append(right[uid])
                else:
                    left = (graders[a][key].get("criteria") or {}).get(criterion)
                    right = (graders[b][key].get("criteria") or {}).get(criterion)
                    if left in GRADES and right in GRADES:  # both could assess it
                        first.append(left)
                        second.append(right)
            same += sum(x == y for x, y in zip(first, second))
            total += len(first)
            kappa = weighted_kappa(first, second)
            if kappa is not None:
                kappas.append(kappa)
        agreement[criterion] = {"pairs": total, "exact": round(same / total, 4) if total else None,
                                "kappa": average(kappas)}

    # can the automatic similarity stand in for "correct"? (grade 1 = correct)
    similarity = {}
    for name in SIMILARITIES:
        pairs = [(runs[key].get(name), (grade.get("criteria") or {}).get("correct")) for _, key, grade in rows]
        pairs = [(value, correct == 1) for value, correct in pairs if value is not None and correct is not None]
        auc = roc_auc([value for value, _ in pairs], [good for _, good in pairs])
        similarity[name] = {"pairs": len(pairs), "roc_auc": None if auc is None else round(auc, 4)}

    return {"file": Path(result).name, "graders": sorted(graders), "graded_answers": len({key for _, key, _ in rows}),
            "answers": len(runs), "variants": variants, "agreement": agreement, "similarity": similarity}


def main():
    parser = argparse.ArgumentParser(prog="python -m eval.benchmark.grading", description=__doc__.splitlines()[0])
    parser.add_argument("results", help="a benchmark_<time>.json that has been graded on the grading page")
    path = Path(parser.parse_args().results)
    summary = summarize(path)
    if not summary["graded_answers"]:
        raise SystemExit(f"Nobody has graded {path.name} yet. Open /grade on the chat server.")
    print(f"{summary['graded_answers']} of {summary['answers']} answers graded by {', '.join(summary['graders'])}")
    for row in summary["variants"]:
        print(f"\n{row['variant']}  ({row['answers']} answers)")
        for key, value in row["criteria"].items():
            if value["n"]:
                print(f"  {key:12} mean {value['mean']:.2f}   graded 1: {value['share_1']:.0%}   (of {value['n']}, "
                      f"{value['cant_assess']} could not be assessed)")
        if row["human_ndcg"] is not None:
            print(f"  {'programmes':12} nDCG {row['human_ndcg']:.2f}   fitting: {row['human_precision']:.0%}   "
                  "(order among the judged programmes; does not show missed ones)")
    print("\nAgreement between graders")
    for key, value in summary["agreement"].items():
        if value["pairs"]:
            kappa = "-" if value["kappa"] is None else f"{value['kappa']:.2f}"
            print(f"  {key:12} same grade {value['exact']:.0%}   kappa {kappa}   ({value['pairs']} pairs)")
    output = path.with_name(path.stem + "_grades.json")
    output.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved: {output}")


if __name__ == "__main__":
    main()
