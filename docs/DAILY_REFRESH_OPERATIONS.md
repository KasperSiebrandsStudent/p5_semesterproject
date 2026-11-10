# Daily metadata refresh

The separate `Jenkinsfile.refresh` uses worker-side checkout and CPU-only BM25.
Its first run is manual. Only after a successful full refresh does it install
`TZ=Europe/Copenhagen` / `H 3 * * *` as the daily Jenkins trigger.
No Ollama lifecycle or generation calls are made.

The selected collectors and canonical mapping rules originate in the user's `dvbi`
project; `data/collectors/source-provenance.json` records their original hashes.
They use a per-run `P5_REFRESH_ROOT`, never the original folders. No experiments
or historical evaluation cases are required. Operator confirmation of source
access is explicit in `P5_SOURCE_ACCESS_CONFIRMED=true`; it is not a legal grant
or a claim of provider-wide coverage. The documented source scope is preserved.

A failed or incomplete source, a count drop over 20%, validation failure, or failed
index round trip preserves `releases/psm-daily/current.json`. The error report is
saved in MinIO under `refresh-runs/<run-id>/report.json` and archived in Jenkins.
A first run with no approved daily release uses `psm-3cat-ard-v1` as its baseline.

To consume the latest approved daily release in the application, set:

```text
DATA_BACKEND=minio
CATALOG_FORMAT=psm-jsonl
MINIO_RELEASE=psm-daily
RETRIEVAL_DENSE=false
```

The release is resolved once per `BM25Search` instance. Both indexes and the
catalogue are verified and pinned together. An existing process keeps its release
until a new search instance is constructed. Without `MINIO_RELEASE`, fixed
`MINIO_DATASET` runs retain their existing behavior. A missing or incompatible
release fails explicitly; no fallback to Kaggle or a mixed release occurs.

Model embeddings remain opt-in and outside this daily CPU refresh.

After a successful refresh, the separate integration job can run `CHECK_RELEASE`.
It downloads and validates the current catalogue and both published indexes,
including search/filter probes, with zero model calls.

The standalone `BUILD_INDEX` implementation passed live Jenkins integration build 3
on 10 November 2026 for all 7,255 baseline records, including upload and clean
download/reload. The first full source refresh is being validated separately.
