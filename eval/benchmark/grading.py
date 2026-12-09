"""Grading a suite run by hand: 1 good, 2 partly, 3 bad, or "can't assess".

The benchmark page (/grade, ui/static/grade.js) works on one suite run
(suite.py) at a time and has two grading tasks:

    answers      the answers of the whole pipelines (pl1, pl2): is each one correct,
                 supported by its sources, relevant, in the right language, clear?
    programmes   per question, every distinct programme any pipeline of any experiment gave
                 to the answer (the pool), graded once: does it fit the question? These grades
                 score the ranking of every pipeline, the ablations included (final.py).

Grading is blind: the page never shows which setup or experiment produced an
answer, the order is shuffled, the programmes of a pool are shuffled too (so
their rank does not show), and the automatic scores only appear in the final
results, after grading.

The graders are fixed (config/eval.yaml, benchmark.grading.graders). Every
grader grades the first `overlap` answers and `pool_overlap` pools, so the
agreement can be measured; the rest is split between the graders. Each
grader's grades are a file of their own, so nobody overwrites anybody:

    eval/benchmark_runs/<run>/grades/<grader>.json   {"answers": {key: grade}, "pool": {question: {uid: grade}}}

Missing information is never forced into a good or bad grade: "can't assess"
is stored as "na", counted apart and left out of means, shares and agreement.

To judge, the page shows two lookups that are facts, not scores:

    citations    every [id] the answer cites, with the title of the programme it points
                 to, or that no programme the model was given has that id (invented)
    reference    what the question set expects (references()): the known relevant titles,
                 the hard requirements, whether nothing should be found, a reference answer,
                 and for a live question the airings found in the frozen programme guide.
                 It names known targets only, so a programme that is not listed can still fit.
"""

import json
import random
import re
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

from config import load_yaml, project_path
from eval.benchmark import runs as run_files
from eval.benchmark.freeze import alive
from eval.benchmark.stats import weighted_kappa

GRADES = (1, 2, 3)
NA = "na"  # can't assess: the information needed to judge is missing

SCALE = [{"value": 1, "label": "1"}, {"value": 2, "label": "2"}, {"value": 3, "label": "3"}]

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

PROGRAMME_HELP = ("Does the programme fit the question? 1: fits. 2: partly fits (right topic, misses a "
                  "requirement). 3: does not fit. Can't assess: the source text lacks what you need to judge it.")

# names for the reply language shown to the grader
LANGUAGE_NAMES = {"da": "Danish", "en": "English", "de": "German", "ca": "Catalan"}

# where it first went wrong, for answers graded 2 or 3
FAILURES = ["routing", "filter", "search words", "synonym or translation", "title not found",
            "ranking", "missing metadata", "invented facts", "language", "live TV time", "other"]

SETTINGS = load_yaml("eval.yaml")


def grading_settings():
    return SETTINGS["benchmark"]["grading"]


def results_folder():
    return run_files.runs_folder()


# ---------------------------------------------------------------------------
# Files: the suite runs, the graders and their grades
# ---------------------------------------------------------------------------

def suite_folder(name, folder=None):
    """The folder of that run, or ValueError. Only plain run names (v001_...) in the runs folder."""
    return run_files.run_folder(name, folder or results_folder())


def suites(folder=None):
    """Every suite run, newest first, with its progress."""
    listed = []
    runs = [path for path in Path(folder or results_folder()).glob("v*_*") if run_files.version_of(path.name)]
    for path in sorted(runs, key=lambda path: run_files.version_of(path.name), reverse=True):
        manifest = run_files.read_json(path / "manifest.json") or {}
        # progress.json is not committed: a run from a teammate has only its manifest
        progress = run_files.read_json(path / "progress.json") or {
            "name": path.name, "status": manifest.get("status", "done"), "started_at": manifest.get("created"),
            "ended_at": manifest.get("ended"), "experiments": manifest.get("experiments"), "phases": []}
        if progress.get("status") in ("starting", "running") and not alive(progress.get("pid")):
            progress["status"] = "stopped"  # the process is gone without finishing
        listed.append({"name": path.name, "version": run_files.version_of(path.name), "progress": progress,
                       "git_commit": manifest.get("git_commit"),
                       "cases": manifest.get("cases"), "limit": manifest.get("limit"),
                       "results": run_files.results_path(path).is_file(),
                       "final": (run_files.final_folder(path) / "final.json").is_file()})
    return listed


def graders():
    return list(grading_settings()["graders"])


def grader_name(name):
    """One of the configured graders, as written in the config, or ValueError."""
    for grader in graders():
        if str(name or "").strip().casefold() == grader.casefold():
            return grader
    raise ValueError(f"Choose one of the graders: {', '.join(graders())}.")


def grades_path(folder, grader):
    return run_files.grades_folder(folder) / f"{grader.casefold()}.json"


def read_grades(folder, grader):
    path = grades_path(folder, grader)
    if not path.is_file():
        return {"answers": {}, "pool": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"answers": data.get("answers", {}), "pool": data.get("pool", {})}


def all_grades(folder):
    """{grader: {"answers": ..., "pool": ...}} for every grader who has graded."""
    return {grader: read_grades(folder, grader) for grader in graders() if grades_path(folder, grader).is_file()}


def write_grades(folder, grader, grades):
    path = grades_path(folder, grader)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"grader": grader, **grades}, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def load_results(folder):
    path = run_files.results_path(folder)
    if not path.is_file():
        raise ValueError("This run has no results yet: wait until it is done.")
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# What a grader sees of one run
# ---------------------------------------------------------------------------

def run_key(run):
    return f"{run.get('variant')}|{run.get('id')}|{run.get('repeat', 1)}"


def criteria_for(run):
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
    """The questions and answers before this one in the same chat (same pipeline and repeat)."""
    if not run.get("conversation"):
        return []
    same = [other for other in runs
            if other.get("conversation") == run.get("conversation") and other.get("variant") == run.get("variant")
            and other.get("repeat") == run.get("repeat") and (other.get("turn") or 0) < (run.get("turn") or 0)]
    return [{"question": other.get("question"), "answer": other.get("answer")}
            for other in sorted(same, key=lambda other: other.get("turn") or 0)]


def programme_facts(programme):
    return {key: programme.get(key) for key in ("source", "year", "duration", "genres", "description",
                                                "audio_languages", "subtitle_languages", "channel",
                                                "start_time", "end_time")}


# ---------------------------------------------------------------------------
# What the grader can check against: the citations and the question set
# ---------------------------------------------------------------------------

def cited_programmes(answer, found):
    """Every [id] of the answer, in order: the programme it points to, or that the model was never given it.

    The same reading of a citation as the automatic check (eval/metrics.citations).
    """
    from eval.metrics import citations

    given = {str(programme.get("uid")): programme for programme in found or []}
    return [{"uid": uid, "given": uid in given, "title": (given.get(uid) or {}).get("title")}
            for uid in citations(answer)]


REQUIREMENT_NAMES = {"source": "broadcaster", "channel": "channel", "live": "on air at",
                     "audio_language": "audio language", "subtitle_language": "subtitles",
                     "max_duration_minutes": "at most (minutes)", "releaseDate": "released from",
                     "age_rating": "age rating", "cast": "cast", "director": "director", "genres": "genre",
                     "title": "title", "description": "about", "keywords": "keywords"}


def run_cases(folder, results):
    """The questions of the run as it asked them: raw/cases.json (dated live questions), else the question file."""
    from eval.benchmark import cases as case_file

    saved = run_files.read_json(run_files.raw_folder(folder) / "cases.json")
    if saved:
        return saved
    path = ((results.get("meta") or {}).get("cases") or {}).get("file")
    try:
        return case_file.read_cases(project_path(path)) if path else []
    except (OSError, ValueError):
        return []


def references(folder, results):
    """{question id: what the question set expects}, for the grader; see the module docstring."""
    raw = run_files.raw_folder(folder)
    live = (run_files.read_json(raw / "live_evidence.json") or {}).get("cases") or {}
    absent = run_files.read_json(raw / "missing_title_evidence.json") or {}
    table = {}
    for case in run_cases(folder, results):
        filters = case.get("expected_filters")
        airings = (live.get(case["id"]) or {}).get("programmes")
        table[case["id"]] = {
            "titles": [{"title": title, "grade": grade}
                       for title, grade in sorted((case.get("expected_titles") or {}).items(), key=lambda t: -t[1])],
            "requirements": None if filters is None else [
                {"field": field, "name": REQUIREMENT_NAMES.get(field, field), "value": value}
                for field, value in filters.items()],
            # constraints: the search words are not a hard requirement, only the rest is
            "requirements_scope": case.get("expected_filter_scope") or "all",
            "no_results": case.get("expected_no_results"),
            "answer": case.get("expected_answer"),
            "must_contain": case.get("answer_must_contain") or [],
            "airings": None if airings is None else [
                {key: airing.get(key) for key in ("uid", "title", "channel", "start_time", "end_time")}
                for airing in airings],
            "timezone": (live.get(case["id"]) or {}).get("timezone"),
            "absent_title": absent.get(case["id"]),
            "notes": case.get("notes"),
        }
    return table


def expected_match(title, reference):
    """The expected title a programme title matches (part of it, any case), as scores.judged_titles reads it."""
    title = str(title or "").casefold()
    matches = [item for item in (reference or {}).get("titles") or [] if item["title"].casefold() in title]
    return max(matches, key=lambda item: (item["grade"], len(item["title"])), default=None)


def answer_item(runs, run, reference=None):
    """One answer as the page shows it: no pipeline name, no automatic score."""
    lead, blocks = split_context(run.get("context"))
    found = run.get("found") or []
    return {
        "key": run_key(run), "id": run.get("id"), "question": run.get("question"), "language": run.get("language"),
        "category": run.get("category"), "turn": run.get("turn"), "earlier": earlier_turns(runs, run),
        "answer": run.get("answer") or "", "error": bool(run.get("error")),
        "reply_language": reply_language(run),
        "context": lead, "has_context": run.get("context") is not None,
        "found": [{"uid": p.get("uid"), "title": p.get("title"), "source_text": blocks.get(str(p.get("uid"))),
                   "expected": expected_match(p.get("title"), reference), **programme_facts(p)} for p in found],
        "citations": cited_programmes(run.get("answer"), found),
        "reference": reference,
        "criteria": criteria_for(run),
    }


def graded_tags(plan):
    """The experiments whose answers are graded by hand (older runs named one, graded_experiment)."""
    if "graded_experiments" in plan:
        return list(plan["graded_experiments"])
    return [plan["graded_experiment"]] if plan.get("graded_experiment") else []


def graded_runs(results):
    """The runs graded by hand: the graded experiments' pipelines, first repeat."""
    plan = results["meta"]["plan"]
    names = {name for tag in graded_tags(plan) for name in plan["experiments"].get(tag, [])}
    return [run for run in results["runs"] if run.get("variant") in names and run.get("repeat", 1) == 1]


def pools(results, depth=None):
    """Per question: every distinct programme any pipeline gave to the answer (its top `depth`).

    Programmes are keyed by uid; the source text is the one the answer model got.
    """
    depth = depth or SETTINGS["benchmark"]["suite"].get("pool_depth", 10)
    pooled = {}
    for run in results["runs"]:
        if run.get("repeat", 1) != 1 or not run.get("found"):
            continue
        entry = pooled.setdefault(run["id"], {"id": run["id"], "question": run.get("question"),
                                              "language": run.get("language"), "category": run.get("category"),
                                              "earlier": [], "programmes": {}})
        if run.get("turn", 1) > 1 and not entry["earlier"]:
            entry["earlier"] = [{"question": turn["question"]} for turn in earlier_turns(results["runs"], run)]
        _, blocks = split_context(run.get("context"))
        for programme in run["found"][:depth]:
            uid = str(programme.get("uid"))
            known = entry["programmes"].get(uid)
            if known is None or (not known.get("source_text") and blocks.get(uid)):
                entry["programmes"][uid] = {"uid": uid, "title": programme.get("title"),
                                            "source_text": blocks.get(uid), **programme_facts(programme)}
    return pooled


def assigned(keys, seed, overlap):
    """{grader: [keys]}: everybody gets the first `overlap` keys, the rest is dealt out in turn."""
    order = sorted(keys)
    random.Random(seed).shuffle(order)
    team = graders()
    plan = {grader: list(order[:overlap]) for grader in team}
    for position, key in enumerate(order[overlap:]):
        plan[team[position % len(team)]].append(key)
    for grader in team:  # each grader in an order of their own
        random.Random(f"{seed}|{grader}").shuffle(plan[grader])
    return plan


def plans(folder, results):
    """The answers and the pools of every grader, and the runs and pools they refer to."""
    settings = grading_settings()
    answers = {run_key(run): run for run in graded_runs(results)}
    pooled = pools(results)
    baseline = results["meta"].get("gemini_baseline")
    seed = baseline or Path(folder).name
    pool_overlap = settings.get("pool_overlap", 5)
    if baseline:
        base_runs = [row for row in results["runs"] if row.get("setup") != "gemini"]
        base_keys = {row["id"] for row in base_runs if row.get("repeat", 1) == 1 and row.get("found")}
        pool_plan = assigned(base_keys, f"{seed}|pool", pool_overlap)
        additions = assigned(pooled.keys() - base_keys, f"{seed}|gemini-pool", pool_overlap)
        for grader, keys in additions.items():
            pool_plan[grader].extend(keys)
    else:
        pool_plan = assigned(pooled, f"{seed}|pool", pool_overlap)
    return (answers, assigned(answers, f"{seed}|answers", settings.get("overlap", 20)), pooled, pool_plan)


def work(folder, grader):
    """Everything the page needs for one grader: their answers and pools, and their grades so far."""
    folder, grader = Path(folder), grader_name(grader)
    results = load_results(folder)
    answers, answer_plan, pooled, pool_plan = plans(folder, results)
    reference = references(folder, results)
    pool_items = []
    for question in pool_plan[grader]:
        entry = pooled[question]
        programmes = [dict(p, expected=expected_match(p.get("title"), reference.get(question)))
                      for p in entry["programmes"].values()]
        random.Random(f"{folder.name}|{grader}|{question}").shuffle(programmes)  # the rank must not show
        pool_items.append({**entry, "programmes": programmes, "reference": reference.get(question)})
    return {
        "suite": folder.name, "grader": grader, "graders": graders(),
        "answers": [answer_item(results["runs"], answers[key], reference.get(answers[key].get("id")))
                    for key in answer_plan[grader]],
        "pool": pool_items,
        "grades": read_grades(folder, grader),
        "criteria": CRITERIA, "programme_help": PROGRAMME_HELP, "failures": FAILURES,
    }


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def _checked(value, allowed):
    if isinstance(value, bool) or value not in allowed:
        raise ValueError("Grades are 1, 2, 3 or can't assess, as offered for that row.")
    return value


def save_answer(folder, grader, key, grade):
    """Store the grade of one answer; returns how many answers and pools that grader has graded."""
    grader = grader_name(grader)
    runs = {run_key(run): run for run in graded_runs(load_results(folder))}
    if key not in runs:
        raise ValueError("Unknown answer.")
    if not isinstance(grade, dict) or not isinstance(grade.get("criteria") or {}, dict):
        raise ValueError("A grade must be an object.")
    criteria = {k: v for k, v in (grade.get("criteria") or {}).items() if v is not None}
    if set(criteria) - set(criteria_for(runs[key])):
        raise ValueError("That criterion is not part of this answer.")
    failure = grade.get("failure") or None
    if failure is not None and failure not in FAILURES:
        raise ValueError("Unknown failure category.")
    grades = read_grades(folder, grader)
    grades["answers"][key] = {
        "criteria": {k: _checked(v, ALLOWED[k]) for k, v in criteria.items()},
        "failure": failure, "note": str(grade.get("note") or "")[:500],
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    write_grades(folder, grader, grades)
    return {"saved": key, "answers": len(grades["answers"]), "pool": len(grades["pool"])}


def save_pool(folder, grader, question, programmes):
    """Store the grades of one question's programme pool ({uid: grade})."""
    grader = grader_name(grader)
    pooled = pools(load_results(folder))
    if question not in pooled:
        raise ValueError("Unknown question.")
    if not isinstance(programmes, dict) or set(programmes) - set(pooled[question]["programmes"]):
        raise ValueError("That programme is not in this question's pool.")
    grades = read_grades(folder, grader)
    grades["pool"][question] = {uid: _checked(value, set(GRADES) | {NA})
                                for uid, value in programmes.items() if value is not None}
    write_grades(folder, grader, grades)
    return {"saved": question, "answers": len(grades["answers"]), "pool": len(grades["pool"])}


# ---------------------------------------------------------------------------
# Progress and agreement while grading (nothing about setups: grading stays blind)
# ---------------------------------------------------------------------------

def agreement(everyone):
    """Per criterion and for the pool: pairs both graders could assess, same grade, weighted kappa."""
    rows = {}
    for criterion in CRITERION_KEYS + ["programmes"]:
        kappas, same, total = [], 0, 0
        for a, b in combinations(sorted(everyone), 2):
            first, second = [], []
            if criterion == "programmes":
                for question in set(everyone[a]["pool"]) & set(everyone[b]["pool"]):
                    left, right = everyone[a]["pool"][question], everyone[b]["pool"][question]
                    for uid in set(left) & set(right):
                        if left[uid] in GRADES and right[uid] in GRADES:
                            first.append(left[uid])
                            second.append(right[uid])
            else:
                for key in set(everyone[a]["answers"]) & set(everyone[b]["answers"]):
                    left = everyone[a]["answers"][key]["criteria"].get(criterion)
                    right = everyone[b]["answers"][key]["criteria"].get(criterion)
                    if left in GRADES and right in GRADES:  # both could assess it
                        first.append(left)
                        second.append(right)
            same += sum(x == y for x, y in zip(first, second))
            total += len(first)
            kappa = weighted_kappa(first, second)
            if kappa is not None:
                kappas.append(kappa)
        rows[criterion] = {"pairs": total, "exact": round(same / total, 4) if total else None,
                           "kappa": round(sum(kappas) / len(kappas), 4) if kappas else None}
    return rows


def answer_done(grade, criteria):
    return all((grade.get("criteria") or {}).get(key) is not None for key in criteria)


def grading_progress(folder):
    """Per grader: answers and pools assigned and graded; and the agreement so far."""
    results = load_results(folder)
    answers, answer_plan, pooled, pool_plan = plans(folder, results)
    everyone = all_grades(folder)
    team = []
    for grader in graders():
        grades = everyone.get(grader, {"answers": {}, "pool": {}})
        team.append({
            "grader": grader,
            "answers": len(answer_plan[grader]),
            "answers_done": sum(answer_done(grades["answers"].get(key, {}), criteria_for(answers[key]))
                                for key in answer_plan[grader]),
            "pools": len(pool_plan[grader]),
            "pools_done": sum(len(grades["pool"].get(q, {})) == len(pooled[q]["programmes"])
                              for q in pool_plan[grader]),
        })
    return {"graders": team, "agreement": agreement(everyone),
            "complete": all(g["answers_done"] == g["answers"] and g["pools_done"] == g["pools"] for g in team)}
