# Catalogue questions for the benchmark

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
does not have exhaustive relevance labels,
reference answers, or reference search phrases. Blank fields deliberately mean
unscored. The generated set should be reviewed for wording and ground truth
before it is treated as a report's final evaluation dataset.
