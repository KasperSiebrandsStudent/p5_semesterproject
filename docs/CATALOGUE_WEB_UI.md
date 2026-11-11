# Catalogue Explorer on DAKI

Open `http://172.24.198.44:8765/` while connected to the cluster/VPN.

A separate, private-network prototype displays generated answers and retrieved programme cards on the left; route, filters, stage timing, citation diagnostics and dataset identity on the right. Programme cards are actual retrieved metadata, not generated summaries. They identify which candidates were cited. Text and model output are rendered as plain text; provider links allow HTTP(S) only. The browser has no model or MinIO credentials and uses a same-origin API on Worker 2.

## Data and computation

- Application and BM25: Worker 2. Existing Ollama models: Worker 3.
- Query engine: `9732962`, Jonas' query-understanding plus the three smoke fixes.
- Pinned VOD catalogue: `20261111T072642Z-97977bf99546`, 2,365 3Cat + 7,027 ARD.
- Uses a checksum-verified, independent copy installed for the new terminal chat. No reads or writes to Jenkins workspaces at runtime. No daily snapshot switching.
- Live and Qdrant are not connected in this UI. Existing cluster services and Jenkins jobs are unchanged.

## Process and API

The Python standard-library HTTP server is a small, private-network demo, not an internet-facing production service. It binds only the Worker's private IP on port 8765, without changing firewall rules. There is no application login: access is governed by the existing cluster network. Do not expose this listener publicly.

A single model request is admitted at a time **within this app**; other apps can still use the shared model server. Each question runs in a child process, which is killed after 240 seconds. The browser polls progress and shows elapsed wall time. Model generation defaults are unchanged; a timeout ends the local worker, not a model-service restart. The operation does not alter data or current pointers.

`GET /api/status`: data/code identity. `POST /api/questions`: JSON `{ "question": "..." }`, at most 1,500 characters; returns a job ID. `GET /api/jobs/<id>`: progress, completed result or error. Browser submissions from foreign origins are rejected. No CORS is enabled.

Questions, worker logs and results are stored in `/home/daki/p5-catalogue-ui/jobs/` for debugging, with a private umask. They are not published in Git. The API retains at most 100 job handles per server lifetime. Disk retention still needs an operational policy. Questions are independent; no conversation memory. Reloading the page does not restore a prior question or cancel its active worker.

## Deployment

Source archive lives in a versioned directory under `/home/daki/p5-catalogue-ui/releases/`; `current` selects the application version. Python uses the terminal chat's existing venv (no new third-party packages). The `ebu-catalogue-ui.service` is an independent user systemd service.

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
