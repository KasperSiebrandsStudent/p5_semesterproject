# Qdrant hybrid operations — 11 November 2026

Full VOD import, direct retrieval acceptance and MinIO publication are complete.
The existing chat/router is unchanged. Hybrid is an explicit opt-in backend.

## Verified state

- GitHub implementation: `1f81e6bd3d084138c089a10f4bcc9227863e78a8`.
- Immutable publisher: `/home/daki/p5-qdrant/releases/1f81e6bd3d084138c089a10f4bcc9227863e78a8`.
- Source bundle SHA256: `d4c2ea844accba10cc2d4a540f44279c06d87b3829dd75366e77337cb261d3ff`.
- Source VOD release: `20261111T140510Z-7c2a5b4fdc42`.
- Counts: 2,643 3Cat + 7,029 ARD = 9,672 records.
- Qdrant 1.20.0 official image pinned to digest in `deploy/qdrant/compose.yaml`.
- 1,024-dimensional BGE-M3 cosine vectors. Model digest and versioned bounded
  text mapping are checked; model-native silent truncation is disabled.
- Actual batches of at most 16 texts. The first full import computed 9,629
  distinct vectors; repeated text accounts for the difference from point count.
- A complete repeat build reused all 9,672 vectors, with no new document encoding.
- All vectors and payloads were read back and compared, not just counted.
- 110 offline tests passed, including invalid filters, cache corruption and
  refusal to switch the pointer after failed acceptance/upload.

## Jenkins and releases

[Qdrant #1](http://172.24.198.42:8080/job/Daki_p5_ebu_project/job/ebu-qdrant-build/1/)
was SUCCESS with the prebuilt full candidate and 27/27 direct controls.
[Qdrant #2](http://172.24.198.42:8080/job/Daki_p5_ebu_project/job/ebu-qdrant-build/2/)
exercised the normal path: exact approved source download from MinIO, full
cache-based collection build, controls, snapshot/cache backups and hybrid activation.
Jenkins #2 was also observed as SUCCESS, and its application publication report passed.

Latest hybrid release: `20261111T150247Z-c284c43e6900`.
Collection: `ebu_vod_20261111T140510Z_7c2a5b4fdc42_49de6837`.
Manifest SHA256: `0e9d6ca191683584e85ed84403e1e53e315ddfabef778b004d76418d2190f8cb`.

The separately named `releases/psm-hybrid/current.json` is active. VOD/live pointers
are not written by the hybrid publisher. An existing client pins an immutable
bundle and collection; it does not mix a moving VOD-current with old vectors.

Our daily job now schedules live and Qdrant asynchronously with the exact
successful handoff ID. It passes empty CANDIDATE_DIRECTORY to build normally and
ACTIVATE_HYBRID=true. No separate Qdrant cron. The first scheduled daily execution
is not yet documented as completed. Both schedule calls currently share one
catchError block; a failure to schedule the live job could skip the Qdrant call.
Actual child execution failures do not propagate to VOD approval.

Forgejo handoff commit: `8f9a098475d7b6c42852ec69eeb8146930181311`.
Saved inline refresh expected Jenkinsfile SHA256:
`ba45cbde87ab31ddd912064aa2cc0705332206068f9601af9165c63b2b7b0fb9`.
GitHub and Forgejo remain independent histories. The publisher code is the
checksum-verified GitHub archive, while the daily VOD checkout is from Forgejo.

## Direct retrieval acceptance

The controls include 20 known-title queries, source/language/subtitle/duration
constraints and a no-match language case. Title Recall@5 was 20/20 on this
specific title sample. Do not describe this as 100% recall on all semantic needs.
English/Danish topic probes were recorded but were not relevance-judged.
The prior failed natural-language routing evaluation remains separate.

First local direct title checks measured warm median 0.0374 s and p95 0.258 s.
Jenkins #1 measured warm median 0.0438 s and p95 1.6902 s. The measurements include
query embedding and retrieval, exclude answer generation, use a small sequential
sample and are not a concurrency/production latency guarantee.

## Access and a terminal example

Qdrant still uses the historic Compose project/container prefix `ebu-qdrant-pilot`,
but now holds full collections too. It listens only on `127.0.0.1:6333` on Worker 2.
Data volumes are backed by local NVMe/ext4. Do not use a different Compose project
name or delete volumes as a shortcut to a restart.

Two private keys exist on the host: writer `deploy/qdrant/.runtime/api-key` and
reader `deploy/qdrant/.runtime/read-api-key`. Reader access was checked to reject
writes with HTTP 403. No key values belong in logs, Git, or this document.

On Worker 2, query the latest tested local bundle without copying MinIO keys:

```sh
cd /home/daki/p5-qdrant/current-code
export CATALOG_FORMAT=psm-jsonl
export QDRANT_API_KEY_FILE=/home/daki/p5-qdrant/deploy/qdrant/.runtime/read-api-key
/home/daki/p5-qdrant/.venv-full/bin/python -m retrieval.qdrant_search \
  --manifest /home/daki/p5-qdrant/artifacts/build-20261111T150216Z-327c82ec/manifest.json \
  --request '{"query":"naturdokumentarer","filters":{"source":"ard"}}'
```

For the facade, set VOD_RETRIEVAL_BACKEND=qdrant-hybrid, and optionally
QDRANT_HYBRID_MANIFEST to a local verified bundle. Without a local manifest, the
consumer resolves the hybrid pointer from MinIO using its configured credentials.
Source/schema/model/code mismatches fail closed; no silent current/fallback switch.
Filter-only requests use the pinned BM25 path without unnecessary query encoding.

The legacy RETRIEVAL_DENSE flag does not select this Qdrant backend. Jonas must
wire the facade/adapter into routing explicitly; Kasper owns retrieval coordination.
The shared run_local_model and Ollama service lifecycle were not modified.

## Backups and remaining checks

The full snapshot was downloaded from Qdrant, uploaded to MinIO, downloaded again
and checksum-verified. The consistent SQLite embedding cache was backed up using
SQLite backup, and passed the same MinIO round trip. The job can seed a missing
local cache from the checked cache object referenced by hybrid-current.

- Snapshot: `hybrid-runs/20261111T150247Z-c284c43e6900/collection.snapshot`.
- Snapshot SHA256: `d4d6486465fc376e7665a24a7714c3b6f98e85981eba7bfdb61598ff17cd1379`.
- Cache: `embedding-cache/ba9c88d1f1be4cf5682b3fd07c0da6a64c2daefd5803916c75b444b7a8192c68.sqlite`.
- 20-post pilot snapshot restore passed; full-catalogue disaster restore from
  MinIO remains a separate exercise. Do not imply that backup checksum validation
  proves a full restore has already been run.
- Rollback CLI is `python -m retrieval.hybrid_release --rollback-release <id>`
  with approved writer/MinIO access. It verifies the referenced bundle/collection
  before replacing hybrid-current. Production rollback has not been exercised yet.
- No automatic collection deletion. Retention and pinned-client lifetime need an
  agreed policy. A single node is not high availability.
- Full relevance judgments, natural-language routing integration, 3Cat-live and
  a completely fresh automated daily chain remain distinct acceptance points.
