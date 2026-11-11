# Qdrant: pilot and full hybrid deployment

Latest status, 11 November 2026: full 9,672-record VOD import, 27/27 direct
controls, cache reuse, MinIO backup and opt-in hybrid publication are complete.
See [current operations](../../docs/QDRANT_OPERATIONS.md) and the
[interactive Danish guide](../../docs/EBU_PIPELINE_GUIDE.html).
The production chat/router remains unchanged. The pilot history below is retained;
its old remaining-work list describes that earlier milestone, not current status.

## Deployment

- Host: `daki-worker-2` (`172.24.198.44`).
- Root: `/home/daki/p5-qdrant`; code is under `code/`.
- Compose project: `ebu-qdrant-pilot`; container `ebu-qdrant-pilot-qdrant-1`.
- Qdrant 1.20.0, official image pinned to digest in `compose.yaml`.
- REST uses only `127.0.0.1:6333`. gRPC and cluster ports are not published.
- Docker volumes: `ebu-qdrant-pilot_storage` and `ebu-qdrant-pilot_snapshots`.
  Docker storage is backed by local ext4 on NVMe, not NFS or MinIO.
- Private API key and production configuration live in `deploy/qdrant/.runtime/`.
  The directory and files are restricted and excluded from Git. Do not print or
  copy these files into reports. Container configuration is mounted read-only.
- No new Python SDK dependency: the pilot uses Python's standard REST client,
  with the existing project's JSON Schema validation environment.

From an SSH session on Worker 2:

```sh
cd /home/daki/p5-qdrant
docker compose -p ebu-qdrant-pilot -f deploy/qdrant/compose.yaml ps
docker compose -p ebu-qdrant-pilot -f deploy/qdrant/compose.yaml logs --tail 40
```

For another machine, use an SSH tunnel rather than opening the pilot port:

```sh
ssh -N -L 6333:127.0.0.1:6333 daki-worker-2
```

The API key is still required. There is not yet a distributed read-only credential
or connection from the production chat. No secrets are included in this runbook.

## What passed

Source release `20261111T072642Z-97977bf99546`, catalogue SHA256
`7fb0be9403ac927d56bc3d99979ace25c99145183de5ef57691ead75069b1b48`.
This is historical source data, not a fresh harvest performed by Qdrant.

The pilot validates the catalogue using the existing VOD reader, selects the
first ten stable sorted IDs per provider, and embeds title, description and
categories. It uses actual HTTP batches of four, no source video/manifest fetches,
and no text truncation. Model identity is checked before and after document
encoding. The model tag must resolve to the expected digest.

- Collection: `ebu_vod_pilot_20261111T135109Z_efef33a2`.
- BGE-M3 model digest: `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`.
- Observed dimension: 1024, cosine distance.
- 20 vector/identity round trips and two provider-filter controls passed.
- Repeated upsert retained the same 20 identities and exact payloads.
- Container was recreated with the same volumes; all 22 controls passed again.
- Snapshot was downloaded and restored to a separate `_restored` collection;
  all 22 controls passed there too. Unauthenticated collection access was rejected.
- Snapshot SHA256: `4254d16d6f066437b22e095e635a1820efb82385e96efd6b5adfc2eedd83efcc`.
- Two offline boundary tests cover scoped identity and invalid vectors.

Two real English/Danish semantic queries were also executed and their results
recorded. They have **not** been judged for relevance. Identity-filtered self
matches are persistence tests, not evidence of semantic search quality.

Reports are in `/home/daki/p5-qdrant/artifacts/pilot-01/`. `pilot-state.json`
contains vectors and the test input; reports never contain the API key.
`recovery.snapshot` is local only; MinIO backup is not connected yet.

## Repeat checks

Use the existing Python environment containing jsonschema. From the deployed code:

```sh
cd /home/daki/p5-qdrant/code
export QDRANT_API_KEY_FILE=/home/daki/p5-qdrant/deploy/qdrant/.runtime/api-key
/home/daki/workspace/Daki_p5_ebu_project/ebu-live-refresh/.venv-live/bin/python \
  -m retrieval.qdrant_pilot --verify-only \
  --output /home/daki/p5-qdrant/artifacts/pilot-01
```

To create another small pilot, pass `--catalogue` and a new, nonexistent
`--output` directory instead of `--verify-only`. This initial script deliberately
accepts only the documented catalogue hash and model digest. It does not support
arbitrary production releases. The next implementation must use validated
release manifests rather than simply deleting these checks.

`retrieval.qdrant_pilot_recovery` expects external container recreation first.
It creates a `_restored` collection and is a one-off recovery test; repeating it
against an existing restored collection should use a new pilot, not overwrite an
unknown collection. Never run `docker compose down -v` against these data.

## Remaining integration

1. Replace this deliberately fixed pilot with a release-driven builder: hashes,
   schema/model/config versions, finite real batches, persistent vector cache,
   count guards, failed-build reports and immutable candidate collections.
2. Add the retrieval adapter with all contract filters before dense top-k,
   matching BM25 release, RRF and explicit backend selection. Agree with Kasper
   on the adapter; Jonas retains ownership of routing.
3. Evaluate full-catalogue retrieval on judged questions and record latency.
4. Create the separate Jenkins Qdrant job and credential wiring via CLI/API;
   connect it only after manual end-to-end acceptance. Keep existing jobs unchanged.
5. Implement snapshots to MinIO, restore verification, monitoring and rollback
   through a pinned hybrid manifest. No automatic collection deletion yet.
6. Add live through its own validated release and time-dependent eligibility.

The pilot leaves both active MinIO pointers and the production retriever unchanged.
Single-node persistence is demonstrated, high availability is not provided.
