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
the fields every programme has, whatever broadcaster it comes from. Build it once, with 10 programmes per broadcaster:

```sh
python -m data.psm.build_database           # --all for the whole catalogues
```

The first start of the chat builds the BM25 and embedding indexes in
`data/indexes/`, after that they are loaded from there. Without the cluster
the page can replay recorded runs:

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
| Load models | Starts Ollama on GPU Worker 3 and pulls the three models | no |
| Database | Builds the database again, `ALL_PROGRAMMES` for the whole catalogues | no |
| Host UI | Starts the chat, http://172.24.198.44:8766 | yes |
| Run test | Asks the chat two questions (`eval/smoke.py`) | yes |

The Jenkins job `general-pipeline` checks GitHub every 5 minutes and runs a new
commit on `main` with the defaults. It also runs the Database step with the
whole catalogues as often as `UPDATE_DATABASE` at the top of the `Jenkinsfile`
says, now every night at about 4. If there is no database yet, Host UI builds a small one first. The database and the search indexes are
kept in the Docker volumes `ebu-chat-qdrant` and `ebu-chat-indexes`.
