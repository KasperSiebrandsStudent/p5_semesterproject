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

## Incident check, 10 November 2026

The first daily run failed during ARD details after 4,750 of 7,185 items with
HTTP 500. Its report has `activated: false`; no daily trigger was installed.
The existing baseline remains available. This was separate from
`run_local_model` build 61, which failed during controller-side SCM loading with
`Failed to exec spawn helper` while starting `git init` in the controller cache.
The latter log points to a possible JDK/process-launch mismatch, not proof of a
missing Git installation. Worker-side checkout used Git 2.43.0 successfully.
The controller's system/JDK logs and any recent Java update should be checked by
its operator before arranging a Jenkins restart. Neither the shared model job,
global Git settings nor the controller service was changed by this integration.

ARD retries 429, 5xx and network/read errors up to three extra times. It honors
`Retry-After` seconds and HTTP dates; if the requested wait exceeds 120 seconds,
the run stops instead of retrying before the server's requested time. With no
valid header, delays are 5, 10 and 20 seconds. Authentication and unexpected HTTP
errors stop the harvest. Exhausted transient detail errors are marked `failed`,
whereas 404/410 are `unavailable`. Each retains the actual retry count and a raw
response reference when a complete body was saved. Ten consecutive failed details
stop the collector. The existing resume guard after a final 429/5xx is unchanged.

Continuing after an individual failed detail only preserves diagnostic evidence;
`refresh.check_source_states` still rejects any ARD failures before normalization,
index building or release activation. A partial harvest is never an approved
daily release under the current policy. Passing offline tests does not constitute
a successful live refresh. The next live run must validate the deployed revision
before the daily timer can be installed.
