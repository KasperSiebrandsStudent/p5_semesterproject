"""Benchmark of the whole chat pipeline, driven by a CSV of questions.

    python -m eval.benchmark                       # see eval/benchmark/README.md for every experiment

The package is split by job, in the order a benchmark runs:

    cases.py     reads the CSV of questions and what is expected of each
    setups.py    the setups to compare: router, answer model, searches, limits, rules
    run.py       runs one question through the graph and collects what happened
    scores.py    scores one run against what the CSV expected
    stats.py     spread, confidence intervals and the McNemar test
    summary.py   the tables: per setup and group, broadcasters, setup against setup
    report.py    writes the JSON and the CSV, with the settings that produced them
    language.py  which language an answer is in (the automatic reply-language check)
    freeze.py    freezes catalogue, programme guide and clock while a run goes
    suite.py     every automatic experiment in one run (the benchmark page starts it)
    grading.py   blind grading of answers and programme pools, per grader, with agreement
    final.py     the final results for the report: hand and pooled scores, heatmaps, timings
    labels.py    reads the CSV back after the team has labelled answers by hand
    __main__.py  the command line
"""

# the CSV reader, importable as eval.benchmark.read_cases as before the split into modules
from eval.benchmark.cases import conversations, read_cases  # noqa: E402,F401
