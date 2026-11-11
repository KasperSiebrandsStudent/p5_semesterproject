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

A single model request is admitted at a time **within this app**; other apps can still use the shared model server. Each question runs in a child process, which is killed after 240 seconds. The browser polls six named steps, current-step elapsed time and total elapsed wall time. Completed and skipped steps are distinguished. Model generation defaults are unchanged; a timeout ends the local worker, not a model-service restart. The operation does not alter data or current pointers.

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

The query engine's 27-case run passed 21 cases. Known limits remain: citation checks can falsely flag overlapping titles; models can emit invalid/truncated citations, invent facts, or take a long time. The UI surfaces diagnostics and source metadata; it does not certify model output. Timing is whole-stage wall time, not GPU-only inference time.
