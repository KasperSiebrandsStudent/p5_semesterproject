# UI + Kasper integration

Branch: `codex/ui-kasper-integration`.

## Included history and behavior

This branch merges the current UI branch (through `cd323b7`) with Kasper's `decisionmodel` branch (`588b12d`, including `f7ecf97`). EBU-branded UI, both backend choices, exact terminal timing/progress, Jonas' PSM/live routing contract, explicit ISO language filters, filter-only query handling, overlap-aware citation verification and request-local citation references are retained.

Kasper's config directory, schema generation, Jev removal, CSV importer relocation, bounded legacy dense batches, logging and RRF changes are integrated. Default movie candidate limit is 10; the PSM default is explicitly retained at 5 in `psm_limit_per_source` to avoid an unmeasured ranking/context change.

Decision num_predict/think defaults now use YAML; explicit constructor overrides remain supported, including think=None. LLM environment overrides and .env loading are retained. Generated tool properties use the active XML contract and include PSM provider/language/duration/scope/live fields. Jev imports and dependency entries are removed together.

RRF rejects empty/blank/invalid identities, permits integer zero and supports uid→id fallback. The shared helper uses the configured default RRF k, with explicit overrides supported. Legacy dense cache/batch defaults follow YAML while explicit index-directory overrides remain valid.

PSM entry points continue to use prepared local/MinIO catalogues. Optional legacy Kaggle/CSV preparation is not inserted into the running PSM chat/UI startup path. Config paths for legacy sources are retained; PSM fields remain in the explicit versioned PSM mapping.

## Compatibility and rollout

This branch has not been deployed. The existing cluster UI and scheduled pipelines remain on their existing versions. Jenkins checkout branches/configuration have not been changed.

New builds pin `config/bm25.yaml`, `config/fusion.yaml` and the explicit PSM field mapping alongside the implementation fingerprints. Changed configuration or code is rejected against existing release manifests. Old Qdrant/BM25 manifests must not be edited to pretend compatibility.

Before deployment: build a new approved VOD/BM25 release using this code, then build/test the corresponding hybrid release and use the same source for both UI choices. Preserve source observation timestamps when reprocessing saved captures. Existing embedding caches can be reused only when the fixed model digest and text mapping match; no blanket re-embedding is required merely for a config refactor. Validate the full branch in an isolated job before updating the live launcher/service.

The new YAML settings are startup/build configuration, not a hot-reload UI. Changes require the relevant process restart/build and acceptance checks.

## Validation

- PSM mode: **188 passed**. The separate movie-rating suite is excluded in this process because it requires the other import-time schema.
- Legacy movie mode: **21 passed, 1 skipped** across rating, retrieval and config tests. The skip is the explicitly PSM-only tool-schema check.
- Added checks cover YAML router defaults/overrides, unknown/blank RRF IDs and numeric zero, PSM/live tool fields, actual dense batches/cache directory, RRF config/override and rejection of changed YAML before unpickling.
- Existing metadata/index/source validation, Qdrant contracts, UI boundary, exact timing, language/filters and citation tests pass.
- JavaScript syntax, Python compilation and Git whitespace checks pass.
- No new cluster model evaluation or fresh full-index build was performed for this branch. Passing offline tests is not a complete deployment acceptance test.
