# Local filter-metric prototype

This is an independent offline evaluator. No chat, router, retrieval, model,
Jenkins or Docker code is changed. It starts from main `e0bde77` on the local
branch `prototype/filter-metrics`.

The existing chat can report perfect compliance with the filters that were
actually applied even when the router dropped a user requirement. This
prototype audits both views separately, without deriving expected requirements
from the router's own output.

## API

```python
from eval.filter_audit import evaluate_filters

audit = evaluate_filters(
    records,
    applied_filters={"source": "ard"},
    expected_filters={"source": "ard", "subtitle_language": "en"},
    known_match_uids=["ARD:fixture-en"],
    scope="candidate_pool",
)
```

- `expected_filters=None`: no independent requirements were supplied;
  expected satisfaction is **not evaluated**.
- `expected_filters={}`: explicitly no hard requirements; the metric is
  **not applicable**, rather than 100%.
- Valid requirements classify each supplied row as `match`, `violation` or
  `unknown`. A known violation takes precedence, while per-field unknowns
  remain in the output.
- Missing or invalid metadata is unknown. This includes nonpositive or
  nonnumeric durations. Language fields must contain nonempty lists/tuples
  of codes; malformed values are not interpreted as reliable negatives.
- Invalid filter arguments, such as a duration beyond the XML schema bounds,
  receive `invalid_filters` and no compliance score.
- Empty results have null compliance. With known positive IDs, known-match
  recall is zero; with no known positives its denominator is undefined.
- Unsupported fields remain explicit and unknown. This prototype supports
  source, audio language, subtitle language and maximum duration only. It
  does not evaluate title/theme relevance, live windows, age or geography.

The result exposes applied and expected summaries, missing/changed/extra
filters, field-level evidence and optional known-match recall. Case and
numeric-string normalisation prevent superficial value-format differences
from appearing as changed requirements.

Known-match recall uses exact `uid` values scoped to the reference snapshot.
It never substitutes native `source_id` for `uid`. Missing returned identities
or invalid filter plans prevent a recall score. Counts and compliance use
returned rows; recall uses unique UIDs. Do not present this as recall over the
whole catalogue unless the supplied known-positive list is exhaustive.

## Offline demonstration

```sh
conda run -n p5 python -m eval.filter_audit_report \
  --input eval/cases/filter_audit_v1.json \
  --output /tmp/filter-audit-demo
```

This writes a standalone JSON report and a Markdown comparison. The included
fixtures are synthetic, and cover a dropped subtitle requirement, no supplied
expectations, explicitly no requirements, an invalid plan and empty results.
The command refuses to overwrite an existing report.

The reporting layer hashes its input and evaluator source. A real evaluation
also needs the snapshot, code commit, configuration and pool scope recorded
by the caller. For the local real-data replay, original cases and records are
saved in the workspace output folder, outside the repository.

## Tests and interpretation

Tests cover requirement preservation, unknown metadata, valid/invalid duration
boundaries, empty results, unsupported fields, identity handling and the
reporting interface. Use the project's Python environment:

```sh
conda run -n p5 python -m pytest tests/test_filter_audit.py -q
conda run -n p5 python -m pytest -q
```

The author uses isolated local test dependencies with
`conda run -n p5 env PYTHONPATH=/private/tmp/ebu-eval-testdeps ...`.

Match/violation refers to the supplied metadata. It is not independent
verification of the broadcast or proof that a broadcaster's language list
is complete. A missing field never proves absence of that feature.

Expected requirements currently come from explicit evaluation fixtures.
Automatic interpretation of arbitrary user requests remains separate work.
The prototype does not fix routing, integrate the earlier citation/lookup
branch or change any shared UI. Review the field contract with the group
before any shared integration.
