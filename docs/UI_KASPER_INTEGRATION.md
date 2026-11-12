# UI + Kasper integration

Branch: `ui-kasper-integration`.

## Included history and behavior

This branch merges the current UI branch (through `cd323b7`) with Kasper's `decisionmodel` branch (`588b12d`, including `f7ecf97`). EBU-branded UI, both backend choices, exact terminal timing/progress, Jonas' PSM/live routing contract, explicit ISO language filters, filter-only query handling, overlap-aware citation verification and request-local citation references are retained.

Kasper's config directory, schema generation, Jev removal, CSV importer relocation, bounded legacy dense batches, logging and RRF changes are integrated. Default movie candidate limit is 10; the PSM default is explicitly retained at 5 in `psm_limit_per_source` to avoid an unmeasured ranking/context change.

Decision num_predict/think defaults now use YAML; explicit constructor overrides remain supported, including think=None. LLM environment overrides and .env loading are retained. Generated tool properties use the active XML contract and include PSM provider/language/duration/scope/live fields. Jev imports and dependency entries are removed together.

RRF rejects empty/blank/invalid identities, permits integer zero and supports uid→id fallback. The shared helper uses the configured default RRF k, with explicit overrides supported. Legacy dense cache/batch defaults follow YAML while explicit index-directory overrides remain valid.

PSM entry points continue to use prepared local/MinIO catalogues. Optional legacy Kaggle/CSV preparation is not inserted into the running PSM chat/UI startup path. Config paths for legacy sources are retained; PSM fields remain in the explicit versioned PSM mapping.

## Compatibility and rollout

The cluster UI was deployed on 2026-11-12 from commit `a1a06338d214d6b86fed183cb86bef0a40b8c99e` at `http://172.24.198.44:8765` (VPN). Both backend choices use the new compatibility release `20261112T084333Z-aefc41f1155b`, with 2,643 3Cat and 7,059 ARD VOD records.

This is an isolated UI deployment. Scheduled pipelines, the shared MinIO daily/hybrid pointers, and Jenkins checkout/configuration remain on their existing versions. The UI does not automatically follow the branch or the daily pointers.

New builds pin `config/bm25.yaml`, `config/fusion.yaml` and the explicit PSM field mapping alongside the implementation fingerprints. Changed configuration or code is rejected against existing release manifests. Old Qdrant/BM25 manifests must not be edited to pretend compatibility.

For this deployment, the original nightly source release `20261112T025603Z-89c1661f481f` was first verified with its original publisher code. Its unchanged dataset was used to build genuinely new BM25 indexes and a new Qdrant collection, preserving catalogue bytes and source observation/availability timestamps. The derived release/report explicitly identify the parent, `compatibility_reindex`, `ui-local` scope and no new harvest; they are not a new MinIO daily publication. The existing exact-item ARD quarantine is preserved.

All 9,702 vectors were reused from the digest-checked content cache and all persisted vectors/payloads were verified. The collection is `ebu_vod_20261112T084333Z_aefc41f1155b_5b500369`. Old manifests and collections remain unchanged. Both UI choices load the same rebuilt source. A local-only candidate HTTP service was tested before changing the main service, then stopped.

Future code/config changes require the corresponding compatibility build and acceptance checks. Moving scheduled publishers to this branch is a separate rollout; do not overwrite shared pointers with this local UI release.

The new YAML settings are startup/build configuration, not a hot-reload UI. Changes require the relevant process restart/build and acceptance checks.

## Validation

- PSM mode: **188 passed**. The separate movie-rating suite is excluded in this process because it requires the other import-time schema.
- Legacy movie mode: **21 passed, 1 skipped** across rating, retrieval and config tests. The skip is the explicitly PSM-only tool-schema check.
- Added checks cover YAML router defaults/overrides, unknown/blank RRF IDs and numeric zero, PSM/live tool fields, actual dense batches/cache directory, RRF config/override and rejection of changed YAML before unpickling.
- Existing metadata/index/source validation, Qdrant contracts, UI boundary, exact timing, language/filters and citation tests pass.
- JavaScript syntax, Python compilation and Git whitespace checks pass.
- Cluster rollout: full BM25 rebuild, 9,702 persisted Qdrant vectors checked, **27/27** direct title/filter controls passed (not a semantic quality evaluation).
- Candidate HTTP/LLM smoke: **4/4** cases passed across BM25 and hybrid, including ARD nature search in German and Catalan-audio/under-30-minute 3Cat filtering. Source/audio/duration restrictions, nonempty answers, valid citations and timing/progress were checked. Elapsed times: BM25 37.39 / 15.39 seconds; hybrid 22.94 / 19.37 seconds. The hybrid filter-only case correctly used `bm25-filter-only`.
- An earlier English nature query returned no BM25 hits in the German catalogue. This remains a lexical/cross-language limitation; these four successful cases are not broad relevance or multilingual acceptance.
- The build environment lacked `tqdm` at the final UI-loader check; both loaders were subsequently verified successfully using the actual UI virtualenv. No dependency change to shared services was needed.
- Main-address status/static checks passed after restart; commit/counts matched the accepted candidate. Previous source/data and service configuration are retained for rollback in `/home/daki/p5-catalogue-ui/rollouts/kasper-rollback.json`.
