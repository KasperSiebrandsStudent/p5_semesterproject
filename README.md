# EBU programme finder

One question goes through five steps: routing with FunctionGemma, search with
BM25 and BGE-M3, fusion with RRF, an answer from gpt-oss, and a check of the
citations. The steps are nodes in a LangGraph graph (`orchestrator/graph.py`).

## Folders

| Folder | What is in it |
| --- | --- |
| `config/` | All settings as YAML files, one per part |
| `data/` | The catalogues. `data/psm/` fetches 3Cat and ARD and builds the database |
| `models/` | Routing (FunctionGemma), the LLM and the search template |
| `retrieval/` | BM25, the embedding search and the fusion |
| `orchestrator/` | The graph: its nodes, its state and the terminal chat |
| `eval/` | Tracing, the benchmark, the fact-check and the test of the running chat |
| `ui/` | The chat page with a live view of the graph |
| `deploy/` | The container for the chat |
| `tests/` | Tests, run with `python -m pytest` |

## Run it

The models run on the school cluster, so this needs the school network or VPN.

```sh
pip install -r requirements.txt
python -m orchestrator.main        # chat in the terminal
python -m ui.server                # chat in the browser, http://127.0.0.1:8765
```

The programmes of 3Cat and ARD are kept in a Qdrant database in `data/qdrant/`.
`config/psm.yaml` says where each broadcaster is fetched from and which of its
fields becomes which of ours, and `config/fields.yaml` is our metadata standard:
the shared field names used for both broadcasters. Optional values stay empty
when a broadcaster does not supply them; `metadata_missing` lists shared fields
with no value in that record. Age ratings stay as broadcaster labels (for example `FSK12` or
`CE_TP`) and are separate from numeric movie ratings.

```sh
python -m data.psm.build_database           # uses the configured limit, even with --all
python -m data.psm.build_database --unlimited # fetch the whole catalogues
python -m data.psm.build_database --fresh   # start over after a change in config/psm.yaml
```

Running it again updates the database: only new catalogue programmes are
fetched and embedded, and live current/next slots are refreshed and old slots
removed. The embedding index of the chat in `data/indexes/` is written from the vectors in
the database, so the chat does not embed the programmes again, and the BM25
index is built at the next start.

3Cat's DVB-I schedule API supplies current/next entries for TV3, 3CatInfo, SX3,
and Esport3. Channel 33 is read from 3Cat's official live page because it has no
service ID on that schedule endpoint.

Without the cluster the page can replay recorded runs:

```sh
python -m ui.server --demo
```

## On the cluster

`Jenkinsfile` is the whole pipeline. Every step runs in Docker, and under
"Build with Parameters" in Jenkins you tick the steps to run:

| Step | What it does | On a new commit |
| --- | --- | --- |
| Build image | Builds `deploy/ui/Dockerfile` on GPU Worker 2 | always |
| Code test | Runs the unit tests in the container | yes |
| Load models | Checks Ollama GPU access on GPU Worker 3, recreates a container with broken GPU access, and pulls the three models when selected | runs with Host UI or when selected |
| Database | Updates within the configured cap; `ALL_PROGRAMMES` fetches everything; `RESET_DATABASE` clears and rebuilds at the configured cap | no |
| Host UI | Starts the chat, http://172.24.198.44:8766 | yes |
| Run test | Asks the chat two questions (`eval/smoke.py`) | yes |

The Jenkins job `general-pipeline` checks GitHub every 5 minutes and runs a new
commit on `main` with the defaults. It also runs the Database step with the
configured cap as often as `UPDATE_DATABASE` at the top of the `Jenkinsfile`
says, now every night at about 4. Select `RESET_DATABASE` under Build with
Parameters to clear the existing collection and rebuild at the configured cap.
Select `ALL_PROGRAMMES` to fetch the whole catalogue. If there is no database yet, Host UI
builds a small one first. The database and the search indexes are kept in the
Docker volumes `ebu-chat-qdrant` and `ebu-chat-indexes`.
