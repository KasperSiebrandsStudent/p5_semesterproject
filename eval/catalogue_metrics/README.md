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

## Version 2: ZDF and dated live TV, still 100 questions

`eval/cases/catalogue_bilingual_100_v2.json` is the authoritative new set.
Its CSV is exported for the existing benchmark. V1 and its report are unchanged.

| Group | Danish/English pairs | Questions |
| --- | ---: | ---: |
| ARD VOD | 12 | 24 |
| 3Cat VOD | 12 | 24 |
| ZDF VOD | 12 | 24 |
| Live guide: ARD 5, 3Cat 4, ZDF 5 | 14 | 28 |
| Total | 50 | 100 |

Twenty-four V1 pairs retain their exact wording and gold, with their old IDs
recorded as `legacy_case_id`. New IDs start with `catalogue-v2-` to avoid mixing
the two versions. The selected source records include the full descriptions
available in the application index, language/duration fields and source identity.
All 50 targets were uniquely resolved against a read-only copy of container 128's
existing indexes and cached guides on 25 November 2026, 09:55 UTC. The observed
catalogue held 4,309 ARD, 2,690 3Cat and 726 ZDF records. This does not establish
that a separately frozen catalogue has identical content: validate it before use.
Two initially considered ZDF records were ambiguous duplicates and were replaced
by uniquely resolved targets; no model output was used to select the gold.

Live requests name **25 November 2026, a time and a channel**, interpreted in
`Europe/Berlin`. The target holds the exact source event, channel, start/end and
evidence hash. This avoids relying on the real current time for “now” or
“tonight”. It does not test relative-time understanding. Keep the corresponding
EPG snapshot: a frozen VOD database alone does not preserve live schedules.
These live answers are metadata-backed schedule expectations, not proof that a
stream was reachable, had geographic rights or actually broadcast as scheduled.

The current main's benchmark suite freezes guides and the clock within a run.
Its freeze starts from whatever guides are available then; it does not by itself
archive or restore the historical guide used by this set. Each JSON target saves
its source record for inspection, not a replacement EPG for application search.
For later reproduction use the matching full saved guides, or create a new dated
version and revalidate the live gold. Report live results separately using
`category=live`. Do not compare title-only live metrics: the CSV intentionally
leaves live `expected_titles` blank because they cannot prove channel/time/event
identity. Review those from JSON and the saved benchmark context.

```sh
# Offline structure, bilingual gold and evidence checks; no inference or network.
python -m eval.catalogue_metrics.dataset_v2
python -m eval.catalogue_metrics.dataset_v2 --export-csv
python -m pytest tests/test_catalogue_dataset_v2.py -q

# Optional: verify against a read-only metadata export of the actual frozen data.
# JSON shape: sources.ARD/3CAT/ZDF.movies and guides.ard/3cat/zdf.records.
python -m eval.catalogue_metrics.dataset_v2 --source-snapshot /path/to/snapshot.json

# Only when models/data are ready; this performs model calls and writes results.
python -m eval.benchmark --cases eval/cases/catalogue_bilingual_100_v2.csv \
  --setups default,fg_gemma
```

The suite/UI currently selects its question file through
`config/eval.yaml` → `benchmark.cases`. The team must select the V2 CSV there
before starting the suite; this branch does not change that shared default,
models, application behaviour, database or Jenkins. The old
`eval.catalogue_audit` command is specifically for V1's 25+25 VOD design; use
the V2 validator above for this set.

The CSV has no approved prose reference answers. One known target is not
exhaustive relevance ground truth; generic title labels can match several
episodes. Its `filters_exact` is a strict field/value check, so equivalent
date/time spellings or a title represented in another search field can require
manual review. The JSON distinguishes title preservation from hard constraints.
There are no age/geoblocking requirements and all 100 requests require a search;
ordinary conversation and non-search specificity still need a separate set.

The Google Sheet's separate **V2 – ZDF og live** tab is a review copy, not an
automatic two-way sync or a record of model scores. Its file hash identifies
the exact JSON revision. V1's existing sheet remains unchanged.

## Version 3: generated 200-question suite

`python -m eval.catalogue_metrics.dataset_v3` deterministically builds
`eval/cases/catalogue_bilingual_200_v3.csv` from the standalone source questions
and evidence in `eval/cases/catalogue_200_sources.json`, plus the templates in
`dataset_v3.py`, using seed 42. The benchmark configuration points to
this file. It contains 100 Danish and 100 English questions: 160 search and 40
expected direct-answer turns, including ten follow-ups in ten separate
conversations. Some added search cases reuse the same source targets and schedules;
the translations and paraphrases are not independent catalogue examples.

The generated CSV is a fixed template. When the suite starts it dates the live
questions to the local guide date and fetches and freezes fresh guides. It saves
the actual cases in `raw/cases.json` and guide records in `raw/guides.json` for
the run. A failed guide refresh stops a run containing live cases. Live
programmes and guide coverage change between runs even though the template and
seed stay fixed; review the saved guide and catalogue before reporting results.
The set
does not yet have verified no-result cases, exhaustive relevance labels,
reference answers, or reference search phrases. Blank fields deliberately mean
unscored. The generated set should be reviewed for wording and ground truth
before it is treated as a report's final evaluation dataset.
