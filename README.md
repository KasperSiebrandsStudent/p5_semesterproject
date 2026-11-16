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
| `eval/` | Tracing, the benchmark and the fact-check |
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
fields becomes which of ours. Build it once, with 10 programmes per broadcaster:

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

`Jenkinsfile.ui` watches `main`. Every new commit is tested, built with
`deploy/ui/Dockerfile` and started as the container `ebu-chat-ui` on Worker 2,
at http://172.24.198.44:8766. `Jenkinsfile.database` builds the database again,
by hand, and restarts the chat. The database and the indexes are kept in the
Docker volumes `ebu-chat-qdrant` and `ebu-chat-indexes`. `JenkinsFile` starts the
models (Ollama).

Jenkins reads the code from the Forgejo copy of this repo on the cluster
(http://172.24.198.42:6969/ksiebr24/EBU-project). To push to GitHub and Forgejo
at the same time:

```sh
git remote set-url --add --push origin https://github.com/KasperSiebrandsStudent/p5_semesterproject.git
git remote set-url --add --push origin http://172.24.198.42:6969/ksiebr24/EBU-project.git
```
