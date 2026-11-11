# Jenkins recovery and end-to-end evaluation, 11 November 2026

Data refresh and indexing passed. The live model pipeline failed its strict
acceptance criteria: 1/27 cases passed, while 26/26 direct structured search
controls passed on the same release artifacts.

## Data release

[Refresh #5](http://172.24.198.42:8080/job/Daki_p5_ebu_project/job/ebu-daily-refresh/5/console)
completed SUCCESS at 08:37 CET, using Forgejo runtime commit
`35814f70f651017384ace335b018383a3df49486` (GitHub source `3cda29b`).
All four runtime files were checked against the tested local SHA256 values.
68 offline tests passed; source tests and runbook were also deployed in Forgejo
`2c2d632c985aeeb791692d446710e092abecfe3d`, with identical file hashes.

Recovery restored 10,008 objects from completed failed capture
`20261110T170841Z-abc7054e5f58`, less than 24 hours old. This was a replay of
10 November observations, not a new provider harvest. ARD finished with 7,152
verified details, 47 proven live exclusions, one explicitly approved HTTP 500
quarantine after four logged attempts, and no unresolved failures. All 7,395
request-log entries were preserved. Normal eligibility validation retained
2,365 3Cat and 7,027 ARD records, 9,392 total.

Active release: `20261111T072642Z-97977bf99546`.
Dataset: `psm-3cat-ard-20261111T072642Z-97977bf99546`.
Catalogue SHA256: `7fb0be9403ac927d56bc3d99979ace25c99145183de5ef57691ead75069b1b48`.
Index prefix: `indexes/20261111T073712Z-1ba644e62961`.
Dataset and both BM25 index MinIO round trips passed before activation.
The release documents `quality_status=approved_item_quarantine` and its exact
exception; it does not claim complete provider coverage.

The normal daily job is saved without a resume argument. Its enabled trigger is
`TZ=Europe/Copenhagen` / `H 3 * * *`, resolving to **03:56 daily**, first scheduled
run 12 November. Only the separate integration jobs were pinned to Worker 2.

## Model test

[Smoke #2](http://172.24.198.42:8080/job/Daki_p5_ebu_project/job/ebu-pipeline-smoke/2/console)
waited for refresh #5, downloaded the exact active release, and ran all 27 cases
from 08:37:24 to 08:41:51 CET. No acceptance criteria were relaxed.

| Check | Result |
|---|---:|
| Complete end-to-end cases | 1/27 |
| Search cases meeting every check | 0/26 |
| Greeting routed and answered without search | 1/1 |
| Correct top-level route type | 27/27 |
| Requested filter keys extracted | 1/26 (that value was invalid) |
| Nonempty search results | 10/26 |
| Retrieved rows satisfy all requested conditions | 2/26 |
| Expected title retrieved and cited | 5/20 |
| Citation checks pass on search cases | 7/26 |
| Direct structured title/filter controls, no model calls | 26/26 |

Examples in the actual routing traces:

- An explicit 3Cat title request becomes `source=3`, so it returns no hits.
- Other 3Cat requests become `category=Catalan`, although no such category was
  requested. ARD requests similarly gain a false `category=German` filter.
- A request for Catalan audio becomes query `3` plus `audio_language=ca`, losing
  the provider constraint. Other requests lose subtitle and duration constraints.

The direct controls reused the exact selected titles and requested source,
audio, subtitle and duration conditions, loaded checksum-verified release index
artifacts, and supplied correct structured fields directly to the search code.
All 20 title and six filter controls passed. This isolates a major failure in
routing/argument extraction; it does not establish that every possible search
or generated answer is correct. Several real model responses had valid cited
records while still failing the user's provider or filter request.

The next model work should validate provider values and field types, preserve
explicit user constraints through fallback, prevent invented category filters,
and rerun these unchanged cases. This task did not change the router or prompts.

Reports and 27 traces were archived in Jenkins and at
`s3://ebu/runs/20261111T074152Z-a6c19da63cf3/`, status `failed`.
The manual smoke job has no daily model-test trigger.

## Execution and infrastructure

Harvesting, indexing and the orchestrator ran in Jenkins Python virtual
environments on Worker 2. Models ran in Docker container `ebu-ollama`, image
`ollama/ollama`, on Worker 3. Both `gpt-oss:20b` and `functiongemma:latest` reported
all their loaded model size in VRAM during the test. The Mac only controlled the
work and received reports.

Refresh #3 failed before checkout with remoting stream corruption; Worker 2
then automatically reconnected with a fresh Java process. Refresh #4 hung on
Worker 1 and was explicitly aborted, including its stuck artifact step, before
any harvesting or publication. Worker 1's Java process still mapped deleted JDK
files. This supports the JDK/process-launch diagnosis; it does not prove every
shared model-job error has the same cause. Jenkins documents restarting the
applicable Java process after an in-place runtime upgrade in its
[upgrade guidance](https://www.jenkins.io/doc/upgrade-guide/2.440/).
No shared controller, model container or Worker 1 agent was restarted by this
recovery, and `run_local_model` was not modified.
