# Ground explicit maximum running time

`fix/duration-language-routing` is stacked on `fix/subtitle-language-routing`
(`6155b0b`), which includes the separate FunctionGemma evaluator. Review this
change against its parent branch. No merge, model training or deployment is done.

The Danish request “Find 3Cat-programmer på højst en time” produced a model-chosen
live search; its English counterpart produced a three-minute bound. The new
`apply_duration_requirement` restores `max_duration_minutes=60` from an explicit
inclusive duration phrase. A duration alone is not evidence for `live=now`, so
that field is removed when the original request contains no guide, period,
clock, date or explicit channel evidence. Explicitly requested live scope remains.
Other fields and the free search query remain unchanged.

Supported forms are simple inclusive bounds such as “at most”, “no longer than”,
“up to”, “højst” and “maksimalt”, with numeric minutes/hours, one/en/én and half
an/en halv hour. Decimal hours must yield whole minutes, within the schema's
1–600 minute range. Strict “under”, compound amounts, alternatives, optional
wishes, quoted titles and recognised metadata questions are deliberately not
turned into new hard bounds. This safeguard does not validate all other model
output or fix unrelated intent errors. No general-purpose natural-language
parser is claimed.

The actual database filter is inclusive: 3600 seconds passes a 60-minute maximum;
3601 seconds fails. Corrections keep the old/new value, matched phrase and reason
in tracing, execution history and audit reports.

Validation:

- 270 tests passed (42 new tests on this branch).
- All 50 Danish/English questions ran three times against the existing model.
  Both one-hour requests were correct in all six target trials. The subtitle
  fix remained effective. No call errors were recorded.
- Structured-requirement correctness rose from 72% to 76% versus the parent run.
  Raw model correctness remained 64%. This is a routing-rule improvement, not a
  model-training improvement or answer-quality score.
- Controlled replay of the exact parent model outputs gives 72% → 76%, changes
  only FG24_da and FG24_en, and has no previously correct cases becoming wrong.
- The final boundary/overflow guards were added while inference was running;
  replay of all 150 saved outputs with the final code confirms identical routes.
  The original run manifest is preserved; separate validation records the final
  source hash. The full test suite ran on that final code.

The test set is a known diagnostic/regression set, not certified unseen data.
Initial topic/genre judgments remain separate and require group review.

```sh
python -m pytest -q
python -m finetune.evaluate --cases eval/cases/functiongemma_bilingual_v1.json --repeats 3
```
