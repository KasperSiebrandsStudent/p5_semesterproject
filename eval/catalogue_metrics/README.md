# Catalogue-grounded bilingual evaluation

This directory contains pure evaluation functions (`checks.py`). They do not
change routing, search, the database, the UI, or Jenkins.

The new experiment is **100 questions: 50 Danish/English pairs** about 25 ARD
films and 25 3Cat programmes. The two languages have identical gold constraints
and the same known relevant programme. Questions and gold are in
`eval/cases/catalogue_bilingual_100_v1.json`; a CSV copy is provided for the
team's existing `eval.benchmark` command. The JSON is the authoritative version.

## What the checks mean

| Check | Definition | Limit |
| --- | --- | --- |
| Tool selection | `search_db` selected for a catalogue request | All 100 cases are positive search requests; this does not measure false positives on general conversation. |
| Constraints | Every requested source/audio/subtitle/runtime field has its canonical value and no unrequested hard constraints were added | Does not establish correct topic understanding. |
| Full title preservation | The full requested title remains in query/title/description/keywords | Strict diagnostic: a shorter but valid title alias can be flagged. Inspect this separately from retrieval. |
| Structured pass | Correct tool + constraints + full title preservation where requested | Not overall answer accuracy and not a semantic score. |
| Raw vs final | Score the parsed raw output and the final scoped route from the **same** model inference | Shows postprocessing effects without two separate model calls. |
| Catalogue validation | Unique source + normalized episode title + exact evidence hash | Positional UIDs can change. Missing, changed or ambiguous evidence is not scored as a retrieval miss. Native source ID remains in the reference data. |
| Known-target hit@5 | A verified target's current UID occurs in the final five BM25 results | One known relevant result per question; not exhaustive qrels, precision, nDCG, or proof other results are wrong. |
| Pair comparison | Compare structured pass and returned UID order for Danish vs English | Agreement alone is not correctness. |
| Topic review | Inspect original request against every search-bearing field in the route | Currently marked `pending` for content-clue questions; no embedding score is substituted for this review. |

A story set in 1979 must not automatically become a release-year filter. A
programme *about* a Catalan-speaking person must not automatically require
Catalan audio. Subtitles and audio are independent requirements. These traps
are deliberately present in the cases.

## Reproduce

From the repository root, in the project's Python environment:

```sh
python -m eval.catalogue_audit --validate-only
python -m pytest tests/test_catalogue_audit.py -q

# 100 router calls, temperature 0, timeout 60 seconds per call.
# Uses only an already installed model; never pulls models.
python -m eval.catalogue_audit --output eval/results/catalogue-100-routes.json

# Replay those same interpretations against existing trusted BM25 pickle files.
# No more inference; no database/index rebuild; no answer-generation calls.
python -m eval.catalogue_audit \
  --replay eval/results/catalogue-100-routes.json \
  --index-dir data/indexes \
  --output eval/results/catalogue-100-bm25.json

# Optional full chat-pipeline run with the group's benchmark, including answers.
# This is a different experiment and may take substantially longer.
python -m eval.benchmark --cases eval/cases/catalogue_bilingual_100_v1.csv
```

The CSV benchmark uses title matching rather than the JSON audit's evidence/UID
validation. Generic episode titles intentionally have no expected_titles value
in the CSV. Reference answers are blank: we have catalogue relevance evidence,
not manually approved prose answers. Empty expected_query avoids scoring a
valid translated paraphrase as a lexical mismatch.

For another run, preserve the dataset hash, code revision, installed model
digest, configuration, index hashes/counts and timestamps. Review catalogue
drift before interpreting a lower hit rate. Temperature 0 is not a guarantee
of bit-for-bit identical inference. The 50 pairs are paired observations, not
100 independent samples.

## Scope of this version

Convenience sample based on previously available local metadata, validated
against the current catalogue. It is not representative of every programme,
provider genre or phrasing. No age/geoblocking tests, live-guide benchmark,
hybrid/dense benchmark or answer-quality evaluation is claimed here. Existing
shared application and deployment code is unchanged.
