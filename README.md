# EBU programme finder

A search assistant that finds programmes across the catalogues of several
public service broadcasters with one question. It is a 5th semester project in
Applied Artificial Intelligence at Aalborg University, made in collaboration
with EBU Technology & Innovation on the case "AI Media Assistants and Public
Service Media".

## The project

Every broadcaster has its own catalogue, its own metadata and its own search,
and the searches mostly match keywords. A viewer who wants a German crime series
or a documentary about the sea has to search each service on its own. The
project starts from this problem statement:

> How can a viewer find programmes that match their request and are available
> to them across the catalogues of several EBU member broadcasters through a
> single natural-language request, with a verifiable source for every result,
> while each broadcaster keeps control of its own content and the results
> reflect a selected set of PSM values?

The programme finder answers that with a proof of concept for 3Cat, ARD and ZDF.
A question in plain language searches all three catalogues at once, and the
answer lists programmes from each of them. Every programme links to the
broadcaster's own page, so the viewer watches it on the broadcaster's service.
The catalogues stay with the broadcasters: they are read through their open
interfaces and mapped to one shared structure. All models are open and run on
the university's own hardware.

Questions it can answer:

- "Krimiserier på tysk"
- "A documentary about climate change"
- "What is on ARD tonight?"

## How it works

One question goes through five steps: routing with FunctionGemma, search with
BM25 and BGE-M3, fusion with RRF, an answer from the language model in
`config/llm.yaml`, and a check of the citations. The steps are nodes in a LangGraph graph (`orchestrator/graph.py`).
Every question is searched once; there is no loop back to the search.

## Folders

| Folder | What is in it |
| --- | --- |
| `config/` | All settings as YAML files, one per part |
| `data/` | The catalogues. `data/psm/` fetches 3Cat, ARD and ZDF and builds the database |
| `models/` | Routing (FunctionGemma), the LLM and the search template |
| `retrieval/` | BM25, the embedding search and the fusion |
| `orchestrator/` | The graph: its nodes and its state |
| `eval/` | Tracing, the benchmark suite and the test of the running chat |
| `finetune/` | Fine-tuning of the FunctionGemma router (`finetune/README.md`) |
| `ui/` | The chat page with a live view of the graph |
| `deploy/` | The container for the chat |
| `tests/` | Tests, run with `python -m pytest` and `node --test tests/*.cjs` |

## Run it

The models run on the school cluster, so this needs the school network or VPN.

```sh
pip install -r requirements.txt
python -m ui.server                # chat in the browser, http://127.0.0.1:8765
python -m eval.benchmark           # the questions in eval/cases/benchmark.csv, scored
```

The benchmark runs every question of a CSV through the same graph as the chat
and scores the routing (tool, search words, filters), the programmes found and
shown, the answer (words it must contain, meaning similarity to a reference
answer, valid citations), the time per step and the tokens. Copy
`eval/cases/benchmark.csv` and fill in your own questions; an empty cell is not
checked, and rows with the same `conversation` run as one chat. Add
`--setups default,gpt_oss,small` to compare pipelines and `--repeats 3` for
steadier times. Results go to `eval/results/` as JSON and CSV. The full suite
of experiments, the grading page and the final results are described in
`eval/benchmark/README.md`.

The programmes of 3Cat, ARD and ZDF are kept in a Qdrant database in `data/qdrant/`.
`config/psm.yaml` says where each broadcaster is fetched from and which of its
fields becomes which of ours. `config/fields.yaml` defines the shared search
fields and the EBUCorePlus JSON-LD context. Qdrant stores the mapped metadata
under `ebucoreplus` in each catalogue payload. See
[the metadata mapping](metadata_overview.md#ebucoreplus-in-qdrant). For the extraction workflow, extensions and known issues, see [data extraction](data_extraction.md).
Optional search values stay empty
when a broadcaster does not supply them; `metadata_missing` lists shared fields
with no value in that record. Age ratings stay as broadcaster labels (for example `FSK12` or
`CE_TP`) and are separate from numeric movie ratings.

```sh
python -m data.psm.build_database           # uses the configured limit, even with --all
python -m data.psm.build_database --unlimited # fetch the whole catalogues
python -m data.psm.build_database --fresh   # start over after a change in config/psm.yaml
```

Set `fetch_workers` in `config/psm.yaml` to control how many programme-detail
requests run concurrently during catalogue extraction for 3Cat and ARD.
It defaults to `8`. A regular database update picks up changes to this setting.

Running it again updates the database: only new catalogue programmes are
fetched and embedded, and the ones that are gone are deleted. Existing catalogue
points receive the EBUCorePlus metadata on the next regular update using their
stored values and vectors. The embedding
index of the chat in `data/indexes/` is written from the vectors in the
database, so the chat does not embed the programmes again, and the BM25 index
is built at the next start.

Live TV is not in the database. When FunctionGemma fills the `live` field
("what is on ARD now?", "TV3 tonight", "3sat at 20:15"), the search reads the
broadcasters' programme guides instead: 3Cat's DVB-I schedule (one call per
channel) and ARD's programme guide (one call per day for all channels), a week
ahead. `data/psm/live.py` keeps the guides in `data/epg/` and fetches them again
when they are older than `epg_refresh_hours`; the channels and their aliases
are in `config/psm.yaml`. Channel 33 has no DVB-I service, so only its now/next
is read, from 3Cat's live page.

```sh
python -m data.psm.live                          # what is on now on every channel
python -m data.psm.live --channel TV3 --when tonight
```

Without the cluster the page can replay recorded runs:

```sh
python -m ui.server --demo
```

## Retrieval evaluation

The retrieval evaluation dashboard stays visible in the left panel beside the
chat. Ask one question in the chat; its BM25, BGE-M3, and hybrid RRF rankings
appear as separate tabs in the panel. Grade each unique programme from 0 (not
relevant) to 3 (highly relevant); the same programme keeps its grade across
tabs. An unsaved DCG@10 preview updates as grades change. Saving adds separate
BM25, BGE-M3, and RRF DCG scores to the dashboard averages. Judgments and rankings are kept in
`eval/results/retrieval_evaluations.json`. DCG uses gain `2^relevance - 1`
with logarithmic rank discount; no relevance scores are guessed automatically.

## On the cluster

`Jenkinsfile` is the whole pipeline. Every step runs in Docker, and under
"Build with Parameters" in Jenkins you tick the steps to run:

| Step | What it does | On a new commit |
| --- | --- | --- |
| Build image | Builds `deploy/ui/Dockerfile` on GPU Worker 2 | always |
| Code test | Runs the unit tests in the container | yes |
| Gemini benchmark replay | Adds the Gemini variant to a completed suite's `dm2` router comparison on GPU Worker 2 | only with `GEMINI_BASELINE` |
| Load models | Checks Ollama GPU access on GPU Worker 3 and pulls the three models when selected | runs with Host UI or when selected |
| Database | Updates within the configured cap. `RESET_DATABASE` clears and rebuilds at that cap. | no |
| Host UI | Starts the chat, http://172.24.198.44:8766 | yes |
| Run test | Asks the chat two questions (`eval/smoke.py`) | yes |

The Jenkins job `general-pipeline` checks GitHub every 5 minutes and runs a new
commit on `main` with the defaults, and runs every six hours at Jenkins-selected
times (`H H/6 * * *`). `FREEZE_CATALOGUE` defaults to enabled for every build.
With this parameter enabled, Jenkins checks for an active benchmark on Worker 2
before an automatic build. If one is active, Jenkins records the build as
`NOT_BUILT` before building the image, checking Ollama or sending smoke-test
questions. Automatic builds can run again on the next trigger after the benchmark
finishes or is stopped. Database updates and UI replacement are also disabled
while `FREEZE_CATALOGUE` is enabled. A benchmark snapshots the live guides and
clock for its own run. When maintenance is needed, clear `FREEZE_CATALOGUE`
under Build with Parameters. Select `DATABASE` and `DATABASE_SOURCE` for an
on-demand update, or select `RESET_DATABASE` to re-fetch and rebuild the selected
catalogue at the configured cap. With `HOST_UI` selected, this maintenance build
replaces the UI container. If there is no database yet, Host UI builds a small
one first. The database and search indexes are kept in the Docker volumes
`ebu-chat-qdrant` and `ebu-chat-indexes`.

The chat and the benchmark suite each run up to two questions at a time.
Ollama defaults to two parallel requests per model and a 16,384-token context
per request. Both Ollama settings are available under Build with Parameters.
To apply them and deploy the latest `/grade` page, run a maintenance build
with `HOST_UI` selected and `FREEZE_CATALOGUE` cleared. An existing Ollama
container is recreated if its settings differ. Schedule the build between
benchmark runs. On GPU Worker 3, `docker exec ebu-ollama ollama ps` shows
whether the active model fits fully on the GPU.

The benchmark page saves its runs, grades, logs and final reports in the
Docker volume `ebu-chat-benchmarks`, mounted at `/app/eval/benchmark_runs` on
GPU Worker 2. The volume persists when Jenkins replaces the UI container. To
copy the files to a directory on that worker while the UI is running:

```sh
mkdir -p benchmark-export
docker cp ebu-chat-ui:/app/eval/benchmark_runs/. ./benchmark-export/
```

Copy that directory from the worker to your own machine as needed. The volume
is local to GPU Worker 2, so back it up separately if the worker or its disk
may be replaced. Do not remove the volume if you want to retain the runs.

### Gemini benchmark on Jenkins

In the trusted Jenkins job's credentials store, add a **Secret text**
credential with ID `gemini-api-key` and the Google AI Studio key as its secret.
Then open **Build with Parameters** and set `GEMINI_BASELINE` to
`v020_20261201-0838` or another completed benchmark folder. The replay uses the
running UI container's catalogue and benchmark volumes on Worker 2. Worker 2
needs outbound HTTPS access to `generativelanguage.googleapis.com`.

Jenkins runs **Load models** automatically for a Gemini replay. It loads
`gpt-oss:20b` and `bge-m3` on Worker 3 and verifies GPU placement before
starting the replay. If Ollama has lost NVIDIA access, clear
`FREEZE_CATALOGUE` to allow Jenkins to recreate the Ollama container. A Gemini
build skips the database rebuild and UI replacement stages.

Jenkins binds the credential only for the replay and supplies it to the process
over standard input. The Docker image, Git repository, and benchmark results
contain no key. Keep the replay job restricted to trusted revisions and users.
The [benchmark instructions](eval/benchmark/README.md#add-gemini-to-a-completed-suite)
describe how to score newly retrieved programmes and generate the final tables.
