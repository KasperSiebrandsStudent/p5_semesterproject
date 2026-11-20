# Filter audit in the existing ECHO UI

Branch `prototype/filter-metrics-ui` adds the evaluator to the existing UI
from main `e0bde77`. It includes `prototype/filter-metrics` as its base.
It does not change routing, retrieval, models, database building or deployment.

## Start it locally

Activate the project's Python environment and run from the repository root:

```sh
python -m ui.server --demo
```

Open http://127.0.0.1:8765 and choose **Demo fixture: show the difference between
applied filters and expected subtitles**. It is explicitly synthetic and needs
no database, VPN or models. The panel shows 100% for applied filters, 33.33%
for expected requirements, and one match, one mismatch and one unknown.
Demo timing is replay timing, not measured model performance.

For real questions, the normal existing local workflow remains:

```sh
python -m ui.server
```

This needs the existing indexes/database configuration and model access as
before. No database rebuild is required merely to enable this UI change.
The shared cluster UI is not updated by checking out this branch.

## What appears

- The answer footer and Filter inspector show a **Filter checks** panel.
- Live requests audit the programmes supplied to the answer model. Recorded
  demos audit cited replay programmes. The panel states the pool explicitly.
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

The UI was exercised locally in demo mode in a browser. This is not a new
live model-quality or whole-catalogue benchmark. Expected user requirements
for arbitrary requests still need an independent evaluation source; this
change deliberately does not guess them. No shared deployment is performed.
