# Preserve an explicit subtitle requirement

Branch `fix/subtitle-language-routing` builds on
`evaluation/functiongemma-performance` (`d153e32`). Review its diff against that
branch; the evaluator is inherited rather than reimplemented. Nothing is merged
into main or deployed by this change.

## Reproduced problem and change

For both of these requests the final route must include `source=3cat`,
`audio_language=ca`, `subtitle_language=en`, `max_duration_minutes=30`:

- Find 3Cat programmes with Catalan audio and English subtitles lasting at most 30 minutes.
- Find 3Cat-programmer med catalansk lyd og engelske undertekster på højst 30 minutter.

The installed FunctionGemma omits the subtitle field in the English request.
`apply_subtitle_requirement` now restores the field from an explicit positive
subtitle clause after the existing scope rules. It leaves query, source, audio
and duration untouched. Both the baseline and fine-tuned router use it. This is
a routing safeguard; it does not retrain or improve the model's raw output.

A correction records old/new values, the matched wording and its reason in the
trace, execution history and audit JSON. An already correct value is unchanged.

## Deliberate limits

The safeguard recognises English/Danish with/med clauses, including linked audio
and subtitle clauses and subtitles-in-language wording. It maps explicit names
for English, German, Catalan, Danish, Spanish and French to language codes.

It avoids adding positive requirements for recognised negatives, optional wishes,
language alternatives, metadata lookups and quoted titles. Unrecognised phrasing
is left to the existing router. This is not a general natural-language parser.
Skipping the safeguard does not validate whatever the model proposed.

The change does not remove hallucinated audio/title filters, choose a different
tool, repair one-hour duration requests or address the programme guide's metadata
coverage. Those are separate errors. Subtitle-only requests that also acquire an
unrequested audio filter can therefore remain incorrect.

## Verification

228 tests pass, including 39 new checks covering both input languages and routers,
positive and ambiguous/negative requests, title/metadata lookups, execution-history
persistence and actual BM25 filtering. The search test excludes programmes with
missing/wrong subtitles and programmes above the duration limit.

The 50 bilingual questions were run three times again against the existing model.
The target English case is repaired in all three trials and the Danish case keeps
its correct filters. Model digest, prompt, schema and dataset match the baseline.

An unrelated English title query produced a different raw model output in this
run. The aggregate score consequently remains 72%, and raw requirements accuracy
is 64% versus the earlier 66%. This is not evidence that this routing rule damaged
title recognition: raw inference happens before the rule, and replay isolates it.
The cause of the cross-run raw-output variation is not established.

Two controlled replays use the exact same saved model outputs for old/new rules:

- Earlier outputs: 72% to 74% correct structured calls; no regressions.
- New outputs: 70% to 72%; no regressions. The three repaired trials are the English
  subtitle case. Two additional Danish cases get corrected subtitle values but
  remain wrong overall because other hallucinated fields are retained.

These are diagnostics on a known regression set, not unseen benchmark claims.
Replay makes no model calls and is not a latency measurement. New model outputs
may vary between runs even with temperature zero and the same tag digest.

```sh
python -m pytest -q
python -m finetune.evaluate --cases eval/cases/functiongemma_bilingual_v1.json --repeats 3
```
