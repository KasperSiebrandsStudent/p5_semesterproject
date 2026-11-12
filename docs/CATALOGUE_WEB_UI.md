# Catalogue Explorer on DAKI

Open `http://172.24.198.44:8765/` while connected to the cluster/VPN.

A separate, private-network prototype lets users choose BM25 or hybrid (BM25 + Qdrant, selected initially) and displays generated answers and retrieved programme cards on the left; route, filters, stage timing, citation diagnostics and dataset identity on the right. Programme cards are actual retrieved metadata, not generated summaries. They identify which candidates were cited. Text and model output are rendered as plain text; provider links allow HTTP(S) only. The browser has no model or MinIO credentials and uses a same-origin API on Worker 2.

## Data and computation

- Application and BM25: Worker 2. Existing Ollama models: Worker 3.
- Query engine: Jonas' query-understanding plus the three smoke fixes, merged with the tested Qdrant integration.
- Pinned VOD catalogue: `20261111T140510Z-7c2a5b4fdc42`, 2,643 3Cat + 7,029 ARD = 9,672. Both backends use the exact same approved source and BM25 artifacts.
- Uses a checksum-verified, independent hybrid source bundle at `/home/daki/p5-catalogue-ui/datasets/20261111T140510Z-7c2a5b4fdc42/`. No reads or writes to Jenkins workspaces at runtime. No daily snapshot switching.
- Hybrid reads the existing Qdrant collection over localhost on Worker 2 using the existing read-only key file. No key is sent to the browser. Live is not connected. Existing cluster services and Jenkins jobs are unchanged.
- A filter-only hybrid query deliberately uses the matched BM25 index without an embedding call; the UI states this explicitly. A textual hybrid query combines BGE-M3 dense results with BM25 using RRF. No silent backend fallback occurs.
- The terminal chat remains pinned to its previous dataset; this deployment changes the UI only.

## Process and API

The Python standard-library HTTP server is a small, private-network demo, not an internet-facing production service. It binds only the Worker's private IP on port 8765, without changing firewall rules. There is no application login: access is governed by the existing cluster network. Do not expose this listener publicly.

A single model request is admitted at a time **within this app**; other apps can still use the shared model server. Each question runs in a child process, which is killed after 240 seconds. The browser polls the actual Trace steps with their original English names and numbers, including `Searching:` under Search database. It shows live elapsed time and final durations with three decimals. Direct answers and early exits display only the actual executed steps. The final `--- TIMING ---` block is produced by Trace.print_timing_summary itself, including marks and total; no translated/grouped timings are substituted. Model generation defaults are unchanged; a timeout ends the local worker, not a model-service restart. The operation does not alter data or current pointers.

`GET /api/status`: data/code identity. `POST /api/questions`: JSON `{ "question": "...", "backend": "bm25" }` or backend `qdrant-hybrid`, at most 1,500 characters; returns a job ID. `GET /api/jobs/<id>`: progress, completed result or error. Browser submissions from foreign origins are rejected. No CORS is enabled.

Questions, worker logs and results are stored in `/home/daki/p5-catalogue-ui/jobs/` for debugging, with a private umask. They are not published in Git. The API retains at most 100 job handles per server lifetime. Disk retention still needs an operational policy. Questions are independent; no conversation memory. Reloading the page does not restore a prior question or cancel its active worker.

## Deployment

The service deployment argument points at the pinned hybrid dataset directory above. Source archive lives in a versioned directory under `/home/daki/p5-catalogue-ui/releases/`; `current` selects the application version. Python uses the terminal chat's existing venv (no new third-party packages). The `ebu-catalogue-ui.service` is an independent user systemd service.

```bash
ssh daki-worker-2 'systemctl --user status ebu-catalogue-ui --no-pager'
ssh daki-worker-2 'journalctl --user -u ebu-catalogue-ui -n 30 --no-pager'
ssh daki-worker-2 'systemctl --user restart ebu-catalogue-ui'
ssh daki-worker-2 'systemctl --user stop ebu-catalogue-ui'
```

Enabling a user service starts it with that user's service manager. Availability after reboot depends on the cluster's user-session/linger configuration; this deployment does not change that policy.

## Verification and limits

Regression tests cover request admission, timeout/release, foreign-origin rejection and invalid input, alongside the query/citation regression suite. Syntax checks cover JS/Python. Browser and live model checks are recorded in the deployment report.

The earlier query engine's 27-case run passed 21 cases on the older 9,392-record snapshot; it is not a new 27-case certification of this 9,672-record UI. Known limits remain: citation checks can falsely flag overlapping titles; models can emit invalid/truncated citations, invent facts, or take a long time. The UI surfaces diagnostics and source metadata; it does not certify model output. Timing is whole-stage wall time, not GPU-only inference time.


## Hybrid and progress verification (11 November 2026)

UI implementation commit: `8e7bb44fe4f2e5914a69fea39804c3690fc4a5be`. The prior terminal and 9,392-record UI deployments are retained separately.

75 relevant offline tests passed across the web boundary, progress transitions/skipped steps, backend/source validation, Qdrant contracts and query/citation/smoke regression. JavaScript syntax and Python compilation passed.

Both actual retrieval choices were checked on Worker 2 against the pinned 9,672-record source: a known ARD title was found with the correct provider; a pure source+duration filter returned only allowed records. The hybrid textual probe recorded `retrieval_mode=qdrant-hybrid`, collection `ebu_vod_20261111T140510Z_7c2a5b4fdc42_49de6837`, and 0.8404 seconds retrieval in that specific direct probe. A pure-filter hybrid probe recorded `bm25-filter-only`, 0.0281 seconds. These are individual measurements, not performance guarantees.

Browser verification also checks actual progress while the model is running and actual model-completed results. Long calls still use the web wrapper's 240-second local process limit. Qdrant remains in its existing Docker container on Worker 2 with localhost-only REST access; UI reads with the existing read-only key. No model/Qdrant service restart, source harvest, new embeddings index or current-pointer change is required for this UI integration.

Final browser checks completed for the same title request with both choices. Both found and correctly cited “Mein Körper. Meine Hände.” on the same 9,672-record release, with no invalid/uncited markers. Hybrid recorded a real Qdrant retrieval (0.0951 s) and 46.4555 s query-pipeline time; BM25 recorded 15.0429 s query-pipeline time. These are individual sequential runs with shared models, not a controlled speed benchmark. The progress list also includes data/index preparation; the lower timing summary measures the query pipeline after preparation. Live progress was visibly observed at step 4/6 and completion at 6/6.


## Terminal-compatible timing display

The current UI retains the EBU visual design but uses exact terminal pipeline labels. A successful search normally has 14 steps from `[1] Route query` to `[14] Show summary`; the actual trace determines names, order and count. Even when hybrid retrieval is selected the existing trace's stage is named `BM25 database search`. The UI does not rename that engine stage.

`--- TIMING ---` includes every recorded step, `mark database_search_done`, `mark llm_answer_done`, `(from start)`, `total` and the terminal's closing separator. Times use a decimal point, three decimal places and `s`, through the same Python formatter. Data/index preparation is a separate unnumbered initial status, outside the query trace and its total.


## Citation overlap fix — 12 November 2026

The citation check now considers actual bounded title occurrences. A short title contained in a longer matched title does not require a second record citation. A separate mention of that short title still requires its own citation. Identical candidate titles are grouped; a citation to one matching record does not require citations to every record sharing the name. Missing citations and unknown/truncated IDs remain errors.

82 relevant tests passed. All 26 saved search-case answers from smoke #3 were rechecked without model calls or changes to the historical report: the five overlap false positives disappeared, and the real truncated-ID failure remained. This is a recheck of saved answers, not a fresh 27-case model run. Earlier overlap limitations described in the historical sections above are superseded by this fix. Existing limitations of model factuality, truncated IDs, runtime and response language remain.


## Short citation references — 12 November 2026

The answer model now receives request-local `[P1]`, `[P2]`, ... references rather than complete PSM IDs. The generation context omits the competing long source_id/uid/id fields. A deterministic map expands only supplied references to the exact full catalogue UIDs before citation verification, critic input and display. The full source context remains available to the critic. Unknown or truncated references are not guessed; unresolved Pn references remain validation errors. The map and original model citation tokens are recorded for audit in the result JSON. Other answer facts still require independent checking.

The original movie-context path is preserved. All data/index/Qdrant manifests and current pointers remain unchanged. This change does not add model retries or change model limits, source retrieval or response-language handling.
