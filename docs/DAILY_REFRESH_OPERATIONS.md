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
stop the collector. The existing resume guard after a final 429/5xx is unchanged for other items.

`refresh.check_source_states` rejects unresolved ARD failures before normalization,
index building or release activation. Two evidence-backed cases are separate:

- A matching `player_live` response with `PERMANENT_LIVESTREAM` or
  `EVENT_LIVESTREAM` is excluded from the VOD catalogue. Its response hash,
  source identity and HTTP 200 evidence are checked again before publication.
- On 10 November 2026 the operator explicitly approved quarantine of exactly
  `Y3JpZDovL3N3ci5kZS9hZXgvbzIyOTE4NDY` (`crid://swr.de/aex/o2291846`).
  `ard_quarantine.json` allows only HTTP 500 after at least four logged attempts,
  with a maximum of one item. Other IDs/statuses still block publication.

Quarantined records are never indexed. Raw evidence and `quarantine.json` remain
in the run archive. Both the run report and release record contain
`quality_status: approved_item_quarantine` and the exact exception. ARD coverage
is explicitly reported as incomplete under this exception, rather than silently
reported as complete.

For a one-off recovery of an archived failed run whose traversal completed:

```sh
python -m data.refresh --work-root artifacts/refresh --resume-run RUN_ID
```

The capture must be less than 24 hours old, measured from its original start.
Source observation timestamps are preserved; recovery does not pretend the data
was fetched again. All normal validation, count-drop, index round-trip and
pointer-last publication checks still apply. Use Jenkins Replay for this one-off
argument. Keep the saved job definition without `--resume-run`, so each scheduled
03:xx Europe/Copenhagen run attempts a fresh harvest.

Live recovery build #5 passed on 11 November 2026 at 08:37 CET. It restored the
completed 10 November capture without changing source observation timestamps,
published 2,365 3Cat and 7,027 ARD records, and verified both dataset and index
MinIO round trips. The daily trigger is now installed at **03:56 Europe/Copenhagen**
(next run: 12 November). The saved Jenkins job harvests fresh data and is pinned
to Worker 2 while Worker 1 has a stale Java process after a JDK replacement.

The separate model smoke test #2 completed with 1/27 strict cases passing;
all 26 direct structured search controls passed. See
[evaluation](evaluations/JENKINS_RECOVERY_2026-11-11.md). Publication proves data
and index integrity; it does not certify the model's query understanding.
