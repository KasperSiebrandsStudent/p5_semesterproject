# Live metadata operations

Live is a separate publisher and release family. VOD defaults, schema and index
code hashes remain intact. Jonas owns model routing; the structured boundary is
`retrieval.catalogue_search.CatalogueSearch` and `docs/contracts/live_search_v1.json`.

## Source and scope

The initial ARD pilot uses the verified raw responses from approved source release
`20261111T072642Z-97977bf99546`, originally fetched on 10 November. It contains
12 permanent live-channel and 35 event responses. This does not establish full
ARD coverage or actual playback. ARD broadcastedOn fields disagree in examples;
no broadcast schedule is inferred from those fields. Explicit availableTo values
are retained as metadata expiry, separately from scheduled start/end.

`pilot_dvbi_3cat.xml` has four linear services (TV3, 3catinfo, Esport3, SX3/33).
The 3Cat parser is implemented and tested, but the local seed has no verified
source URL/fetch observation. It is not published as current 3Cat live data.
`service-list-zdf.xml` is a mixed German service list with 167 services, including
ARD, ZDF and private broadcasters; its filename is not an ARD identity rule.
Do not import those services wholesale as ARD or infer live-channel equivalence
from matching names. All original dvbi reference files remain untouched.

Only metadata is processed. Stream/manifest/segment/subtitle files are not fetched.
Stream references remain in private source artifacts and are excluded from model
context. Empty language lists mean unknown, not an absence of language/subtitles.

## Jenkins

`ebu-live-refresh` uses `Jenkinsfile.live`, an isolated Worker 2 workspace, its own
`.venv-live`, the existing `ebu-minio` credential, and CPU BM25. It has no cron.
The source is an immutable GitHub integration-branch archive deployed to
`/home/daki/p5-live/releases/<commit>` with `SOURCE_COMMIT` and `SOURCE_SHA256SUMS`.
The job resolves `/home/daki/p5-live/current-code` once and verifies every source
checksum before executing. It does not use the shared model job or restart models.

Parameters:

- `SOURCE_RELEASE`: exact immutable approved VOD source release, mandatory for build.
- `HISTORICAL_PILOT`: explicit permission to use historical observations; default false.
- `ROLLBACK_RELEASE`: optional verified live release ID, mutually exclusive with source.

A normal build requires actual source observations no older than 36 hours and no
future timestamp beyond a five-minute tolerance. Historical pilots keep their
real timestamps and report their status explicitly. A recovered VOD capture sets
`fresh_source_harvest_verified=false`; it is not a new network harvest.

The VOD CLI has an optional `--handoff-file` for a build-specific successful
release handoff. The daily job writes `handoff-$BUILD_NUMBER.json`; only after
success does it enqueue the separate live job asynchronously. Live failure does
not change VOD approval. Updating the saved inline VOD script also requires
updating its expected `Jenkinsfile.refresh` SHA256 to match the deployed file.

## Publication and recovery

Live snapshots use explicit `psm-live-jsonl` manifests and their own schema. They
do not mutate CATALOG_FORMAT or pass through the VOD reader. Only included
providers get indexes. ARD-only coverage is explicit; missing 3Cat is not reported
as a completed 3Cat harvest. Channel count drops over 20% require review; event
counts can vary and reach zero when complete source evidence supports it.

Source report/release identity, HTTP status, response byte counts, hashes and
player IDs are checked before normalizing. Live dataset and indexes are uploaded,
downloaded to a clean directory, verified and searched before live-current changes.
The loader binds record provenance hashes to the published evidence manifest.
VOD-current is never written by the live publisher. Failed runs retain local
Jenkins reports and leave the previous live-current intact.

Artifacts:

- `live-runs/<run>/`: source evidence, evidence manifest, controls and report.
- `datasets/psm-live-<run>/`: catalogue, schema and dataset manifest.
- `indexes-live/<run>/`: included-provider indexes and manifest.
- `releases/psm-live/<run>.json` and `releases/psm-live/current.json`.

Use the same job with ROLLBACK_RELEASE to verify and reactivate an old live release.
An old snapshot remains visibly old; rollback does not change observation times.
There is one live publisher and no automatic object deletion. Existing historical
source and VOD releases remain available. Core data activation is independent of
report upload: if only final report upload fails after activation, Jenkins retains
the report locally and the active pointer remains authoritative.

## Search integration for Jonas

```python
from retrieval.catalogue_search import CatalogueSearch, format_results

search = CatalogueSearch(enable_live=True)  # Reuse this instance to pin releases.
results = search.search_request({
    'query': 'news',
    'filters': {'source': 'ard', 'content_scope': 'live', 'live_kind': 'channel'},
})
context = format_results(results)
print(search.releases)
```

The adapter also exposes `.search(filled, limit_per_source=5)` for the existing
orchestrator calling convention. Field specifications are rebuilt from a fixed
allowlist, not trusted from caller-provided XML modes. An omitted content_scope
keeps VOD behavior. `live` and `all` require explicit live enablement. `all` pins
both release IDs and uses RRF rather than comparing raw BM25 scores. live_kind
requires pure live scope. Invalid/unknown fields, provider `3`, bad numeric limits
and non-declared language values are rejected, not dropped. A requested live
provider absent from this release returns a clear validation error, not VOD fallback.

At each search, event eligibility and metadata expiry are recalculated at the
query time. A finite duration condition does not match a channel with unknown
duration. Freshness status is recomputed from actual retrieved_at (36-hour default).
Unknown schedule remains unknown; stale catalogue metadata is not evidence of
what is currently on air. Playback is always marked untested in this version.
The formatter allowlist omits raw data and stream URLs/tokens.

The router/model prompts and production chat entrypoint are not automatically
changed. Jonas must wire the facade and typed context into his routing integration;
this is intentionally separate from passing metadata/index acceptance checks.

## Validation

Run offline regression and live boundary tests:

```sh
PYTHONDONTWRITEBYTECODE=1 RETRIEVAL_DENSE=false PYTHONPATH=.:tests python -m pytest -q -p no:cacheprovider tests
```

The publisher runs `eval.live_controls.check` before activation. A consumer can
repeat the same checks with MinIO credentials supplied by Jenkins:

```sh
python -m eval.live_controls --output artifacts/live-controls.json
```

Tests include scope separation, unknown metadata, time-sensitive expiry,
identity/hash mismatch, corrupt manifests/indexes, source freshness, count guards,
pointer preservation on failure, rollback, evidence binding and successful-only
VOD handoff. This does not certify natural-language routing or EPG completeness.
