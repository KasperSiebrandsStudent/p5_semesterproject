# Filter audit in the existing ECHO UI

Branch `prototype/filter-metrics-ui` adds the evaluator to the existing UI
from main, integrated through `246d800`. It includes `prototype/filter-metrics` as its base.
It does not change routing, retrieval, models, database building or deployment.

## Normal local use

Use the project's usual Python environment, existing database/indexes and model
configuration. Start the UI from the repository root with the normal command:

```sh
python -m ui.server
```

Open http://127.0.0.1:8765 and ask a question as usual. Filter checks are calculated
for each completed search automatically; no separate evaluation command or demo
mode is needed. No database rebuild is required merely to enable this UI change.
Checking out this branch does not update the shared cluster UI.

## What appears

- The answer footer and Filter inspector show a **Filter checks** panel.
- In normal requests the answer footer audits the programmes actually cited in
  the answer. The Filter inspector separately audits the programmes supplied to
  the answer model. Both summaries are stored with the execution; the history
  Analyze detail shows the context summary. The pool is stated explicitly.
- Recorded demos audit cited replay programmes.
- Applied-filter match/mismatch/unknown counts are separated from user
  requirements. Real requests show **Not evaluated — no independent expected
  requirements**, because the router output is not independent gold data.
- Explicit expectations are used only in the labelled synthetic demo.
- Empty results, invalid arguments, unsupported checks and missing metadata
  do not get a misleading perfect score.
- The generic **All requirements met** claim is removed. Historical legacy
  metrics are labelled as applied-filter checks.
- Missing metadata on programme checks uses an unknown marker instead of a
  definite failure where the recorded actual value is absent.
- Real execution history stores the audit with the same run. Its Analyze
  detail can show the stored panel; historical runs without it remain readable.

The palette, typography and layout use the existing ECHO styles. No new
frontend framework or dependency is introduced.

## Validation and limits

Tests cover live response formatting, absent gold data, recorded/synthetic
replays, execution-history persistence and browser-renderer escaping. The
standalone evaluator tests remain in place. The renderer test uses Node when
installed and skips otherwise. `node --check` can check the modified scripts.

```sh
python -m pytest -q
```

172 tests passed after integrating main `246d800` (including its search-again tests). The normal UI (without `--demo`) was exercised in a browser
with the installed FunctionGemma, GPT-OSS and BGE-M3 models, using an already-local
snapshot of 50 real catalogue records (25 ARD and 25 3Cat). The positive ARD
request returned five cited programmes, all matching the applied German-audio
and maximum-100-minute filters. The answer took 12.7 seconds. A second request
with no matches correctly showed no percentage rather than 100%. Both executions
were read back from SQLite with their context and cited-programme audits.

This is a normal-path smoke test, not a full-catalogue benchmark or proof of
answer factual accuracy. Expected user requirements for arbitrary requests still
need an independent evaluation source; this change deliberately does not guess
them. No shared deployment is performed.

## Optional offline demo

`python -m ui.server --demo` is only an optional way to inspect the panel without
models or indexes. Choose **Demo fixture: show the difference between applied
filters and expected subtitles**. This explicitly synthetic example shows 100%
for applied filters, 33.33% for expected requirements, and one match, one mismatch
and one unknown. Replay timing is not measured model performance.
