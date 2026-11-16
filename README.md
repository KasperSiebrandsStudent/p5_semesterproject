# EBU programme finder

One question goes through five steps: routing with FunctionGemma, search with
BM25 and BGE-M3, fusion with RRF, an answer from gpt-oss, and a check of the
citations. The steps are nodes in a LangGraph graph (`orchestrator/graph.py`).

## Folders

| Folder | What is in it |
| --- | --- |
| `config/` | All settings as YAML files, one per part |
| `data/` | The catalogues and how they are loaded |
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

The first start builds the BM25 and embedding indexes in `data/indexes/`, after
that they are loaded from there. Without the cluster the page can replay
recorded runs:

```sh
python -m ui.server --demo
```

## On the cluster

`Jenkinsfile.ui` watches `main`. Every new commit is tested, built with
`deploy/ui/Dockerfile` and started as the container `ebu-chat-ui` on Worker 2,
at http://172.24.198.44:8766. The indexes are kept in the Docker volume
`ebu-chat-indexes`. `JenkinsFile` starts the models (Ollama).
