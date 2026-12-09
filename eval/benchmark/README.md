# Benchmark

Runs a CSV of questions through the same graph as the chat and scores every
answer. Needs the school network or VPN.

```sh
python -m eval.benchmark                                  # the chat as it runs today
python -m eval.benchmark --setups default,gpt_oss,small   # three pipelines on the same questions
```

## The questions: a CSV

The suite runs `eval/cases/catalogue_bilingual_200_v3.csv` (configured in
`config/eval.yaml`). Regenerate it with `python -m eval.catalogue_metrics.dataset_v3`.
The 200 questions include 50 title lookups and 10 no-results questions, made
from five invented titles in Danish and English. At suite start the requested
title is checked against the loaded broadcaster index. The result is saved in
`raw/missing_title_evidence.json`. If the source index is unavailable or has a
matching title, the no-results score is disabled for that question. This check
only covers the titles in the loaded catalogue snapshot.
It builds bilingual on-demand, dated live, direct and follow-up cases from its
own source evidence. See `eval/catalogue_metrics/README.md` for its
coverage and evidence limitations.

If the standard CSV is missing, starting the suite regenerates it. Each run
dates its live questions to the start date in the programme-guide timezone,
refreshes and freezes the guides, and saves the actual questions and guides in
`raw/cases.json` and `raw/guides.json`. A later run may therefore use different
live programmes; compare experiments within the same run.

To write your own, start from `eval/cases/benchmark.csv`. Only `question` is
required; an empty cell is not checked.

| Column | Example | Meaning |
|---|---|---|
| `id` | `usedom` | unique name of the row |
| `question` | `Is there a crime film from Usedom?` | what the user asks |
| `language` | `da` | the language of the question; the summary is split by it |
| `response_language` | `en` | the reply language chosen in the chat (`da`, `en`, `de`); empty: none chosen |
| `category` | `filters` | your own group: title, filters, live, follow-up, result, no-results … |
| `conversation` | `chat1` | rows with the same value are turns of one chat, run in order |
| `expected_tool` | `search_db` | or `llm_answer` |
| `expected_query` | `crime usedom` | the search words the router should give |
| `expected_filters` | `source=ard; max_duration_minutes=30` | `none` = no filters at all |
| `expected_titles` | `Usedom-Krimi=3 \| Tatort=1` | programmes that should be found; `=0-3` is the relevance (default 1) |
| `expected_no_results` | `yes` | nothing fits: the answer must not recommend anything |
| `expected_answer` | `Yes, there is …` | a reference answer, compared by meaning (BGE-M3) |
| `answer_must_contain` | `Usedom \| FSK12` | words the answer must contain |
| `human_label` | `correct` | filled in by hand after a run (see below) |
| `failure_category` | `synonym` | filled in by hand |
| `notes` | | copied to the results |

## The setups

A setup is a whole pipeline, set in `config/eval.yaml` under `benchmark.setups`:

| Setup | Router | Answer |
|---|---|---|
| `default` | FunctionGemma (fine-tuned) | gpt-oss:20b — the chat today |
| `gpt_oss` | gpt-oss:20b | gpt-oss:20b |
| `small` | Gemma 4 E4B | Gemma 4 E4B |

Add your own setup there, e.g. FunctionGemma with a small answer model. Check
the model names with `ollama list` on the server first.

## The experiments

### Add Gemini to a completed suite

Set `GEMINI_API_KEY` in the environment or the ignored `.env` file. Run the
replay where the baseline's catalogue and indexes are mounted, with access to
the usual Ollama server. On Worker 2 the baseline runs are in the benchmark
volume mounted at `/app/eval/benchmark_runs` inside the UI container.

```sh
python -m eval.benchmark.suite --gemini-against eval/benchmark_runs/v020_20261201-0838 --plan
python -m eval.benchmark.suite --gemini-against eval/benchmark_runs/v020_20261201-0838
```

The replay adds a Gemini version of each relevant fine-tuned FunctionGemma
variant in `dm1`–`dm3` and `rt1`–`rt4`. Use `--experiments dm2` to run
only the router comparison. It takes the full saved question set, live guide,
clock, and settings from the baseline. A catalogue fingerprint mismatch stops
the replay before issuing Gemini requests.

Gemini Decision 1 selects the tool. For searches, Gemini 4 Hydrogen fills the
existing search argument schema. The recorded router time and usage cover both
calls when both are made. Google receives the text passed to the router. Router
time to first token is unavailable for this API. The benchmark uses the original
retrieval and answer models. See the [Google Decisions API documentation](https://aistudio.google.com/docs/decisions-api)
and [Gemini 4 Hydrogen model documentation](https://aistudio.google.com/docs/models/gemini-4-hydrogen).

The new run folder combines the Gemini results with the existing rows and
grades. Open that run in `/grade` to judge newly retrieved programmes before
using pooled relevance scores, then generate the final tables there.

Every list option takes comma-separated values, and every combination is run
on the same questions.

| Experiment | Command |
|---|---|
| FunctionGemma vs LLM vs small model (routing and answering) | `--setups default,gpt_oss,small` |
| Ablation: keyword search, meaning search, both | `--retrievers hybrid,bm25,dense` |
| Search limit 5 / 10 / 20 per broadcaster | `--search-limits 5,10,20` |
| RRF limit 5 / 10 / 20 given to the answer | `--final-limits 5,10,20` |
| Keyword rules after the router off / on | `--rules off,on` |
| Steadier times (e.g. 100 questions × 3) | `--repeats 3` |
| Compare throughput with one or more simultaneous conversations | `--workers 1` (default: 2) |
| A quick try | `--limit 5` |

The suite compares FunctionGemma before and after fine-tuning on these same
catalogue questions. The standalone `python -m finetune.benchmark` separately
measures the router on its own test split (finetune/README.md).

## The results

`eval/results/benchmark_<time>.json` (and `.csv`, one row per run).
`eval/results/` is not committed: copy the runs you use in the report to a
folder that is, or pass `--output`.

| Part of the JSON | What it holds | Answers |
|---|---|---|
| `meta` | date, git commit, CSV file and its sha256, variants with their models and limits, catalogue size and date, temperatures, RRF k | can the numbers be reproduced? |
| `summary` | one row per variant and group (`all`, `language`, `category`, `expected_tool`, `path`, `turn`); every score with its 95% interval (`_ci`) and count (`_n`); every time and count as mean, median, min, max, p95, std; tokens per pipeline step | routing performance, timing table, calls and tokens per question, language overview, follow-ups |
| `broadcasters` | per variant and broadcaster: questions, times given to the answer and shown, share, mean/median/best/worst position | how often each broadcaster is presented, and where |
| `shown_by_language` | cards per broadcaster for each question language | cross-lingual: Danish questions → German/Catalan programmes |
| `comparisons` | every pair of variants: McNemar test for right/wrong scores, mean difference for nDCG, similarity, seconds, tokens | is one setup really better? (p < 0.05) |
| `runs` | every question: route, answer, programmes found and shown (with broadcaster), all scores, times, tokens | error analysis |

### The scores

| Score | Meaning |
|---|---|
| `tool_ok` | the router picked the expected tool |
| `query_exact`, `query_f1` | the search words, exactly / partly |
| `filters_exact`, `filters_f1` (+ `_missing`, `_extra`) | the filters, each field=value right or wrong |
| `requirements_share` | share of the programmes given to the answer that meet the filters |
| `found_ndcg`, `found_recall`, `found_reciprocal_rank`, `found_first_rank` | expected titles among the programmes given to the answer |
| `ranking_ndcg`, `ranking_recall`, … | the same in the fused top 10 before the final cut (compares limits fairly) |
| `titles_shown` | expected titles the user saw as cards |
| `must_contain` | share of `answer_must_contain` in the answer |
| `expected_answer_similarity` | meaning similarity of the answer and `expected_answer` |
| `question_answer_similarity`, `answer_programmes_similarity` | meaning similarity of question↔answer and answer↔cited programmes |
| `citations_valid` | share of citations that point to a programme the answer was given |
| `no_results_ok` | "No programmes cited or shown": for `expected_no_results`, the answer cites no programme and shows no card. A recommendation written without a citation still passes; the hand grade Relevant judges whether the answer recommends something wrong |
| `explanation_grounded` | for a question about earlier results: share of its checkable claims the search details confirm: card numbers ("number 2"), the title named with a number, and search ranks ("#3 in the meaning search") of the programme the sentence is about. The reason itself is not checked automatically: that is the hand grade Explanation |
| `path` | direct_answer, search or no_results: the way through the graph |
| `rewritten` | the follow-up step rewrote the question |

Times: `total_seconds`, `follow_up_seconds`, `route_seconds`, `search_seconds`,
`fusion_seconds`, `answer_seconds`, `check_seconds`, `first_token_seconds`
(what the user waits for), `llm_wait_seconds`. Time to first token of the
models themselves: `router_ttft_seconds` and `answer_ttft_seconds` (below).
Counts: `llm_calls`,
`searches`, `input_tokens`, `output_tokens`, `token_stages`.

### Filter comparison and title judgments

Filter scoring preserves the comparison operator: `>3`, `>=3`, `<3` and `<=3`
are distinct requirements. Canonical decimal formatting is ignored, so `>=3`
and `>= 3.00` match; a missing operator is not inferred. Text filters retain
their punctuation, with case and whitespace normalized.

Each entry in `expected_titles` is one judged target and receives credit at
most once. If several retrieved episodes match `Tatort=3`, only the first
match earns gain. Repeats keep their positions with zero additional gain, so
they can still push another target below the cutoff. A result matching multiple
labels is assigned to the highest-graded label; ties prefer the longest label.
Recall, shown-title coverage and missing titles use this same assignment.

These scores measure discovery of the supplied title targets; they are not a
complete relevance judgment of every programme in the catalogue. To judge
individual episodes, give them distinct full titles. Avoid ambiguous overlapping
labels. Earlier benchmark files retain their original scores; rerun the scoring
before comparing results made with the old and corrected metric definitions.

## Everything at once: the benchmark page

Start the chat server and open `/grade` (also linked under Overall results):

```sh
python -m ui.server --demo     # the page only reads and starts runs; the run itself loads the models
```

The page has four steps. Nothing on steps 2 and 3 says which setup or
experiment produced what, and no score is shown before step 4, so the grading
is blind.

**1. Run.** Tick the experiments to run (all are ticked by default) and start
them: the page runs `python -m eval.benchmark.suite --experiments ...` as a
separate process (the chat keeps working, and a page reload does not stop it).
Every experiment has a tag; what it varies is in `config/eval.yaml`
(`benchmark.suite.experiments`), why it is run and which metrics answer it in
`experiments.py`. Each changes one thing of the chat as it runs today
(fine-tuned FunctionGemma routes, gpt-oss:20b answers, both searches, the
chat's limits), so a difference comes from that one thing.

### The experiments

| Tag | Experiment | The question | Why | Metrics (↑ higher, ↓ lower is better) |
|---|---|---|---|---|
| `dm1` | FunctionGemma before and after fine-tuning | Did fine-tuning make the small router better at our tool calls? | The pipeline relies on a 270M-parameter router. Compare the base and fine-tuned model on the same benchmark questions. | Right tool ↑, Search words F1 ↑, Filters exact ↑, Filters F1 ↑, Router time to first token (s) ↓ |
| `dm2` | Router: fine-tuned FunctionGemma vs gpt-oss:20b vs Gemma 4 E4B | Is the small fine-tuned router as good as a large or a mid-sized general model at routing, how much faster is it, and does a routing difference reach the answer? | Routing decides everything after it: a wrong tool or filter cannot be repaired by the answer. A small router is cheap and fast; this shows what it costs in quality against the alternatives. It also answers whether a separate router is needed at all, or the large model can route itself. | Right tool ↑, Search words F1 ↑, Filters exact ↑, Filters F1 ↑, Meets filters ↑, Pooled nDCG@5 ↑, Valid citations ↑, Semantic faithfulness ↑, Question-answer similarity ↑, Routing time (s) ↓, Router time to first token (s) ↓, Question to answer (s) ↓, Input tokens ↓ |
| `dm3` | Keyword rules after the router: off vs on | Do the hand-written rules still fix router mistakes after fine-tuning, or do they cause new ones? | Rules are brittle and language-specific. If the fine-tuned router no longer needs them, they can go. | Right tool ↑, Filters exact ↑, Filters F1 ↑, Meets filters ↑, Pooled nDCG@5 ↑ |
| `rt1` | Search: keyword vs meaning vs both | Does each search add something, and is the fused (hybrid) ranking better than either alone? | Hybrid search costs a second index and a fusion step. It is only justified if it finds programmes one search alone misses, e.g. Danish questions about German or Catalan programmes. | Pooled nDCG@5 ↑, Pooled recall ↑, Pooled precision@5 ↑, nDCG@10 (expected titles) ↑, Recall@10 (expected titles) ↑, Meets filters ↑, Search time (s) ↓ |
| `rt2` | Search depth: 5 vs 10 vs 20 programmes per search and broadcaster | How deep must each search go before the fused top list stops improving? | A deeper search can find more, but costs time. This sets the limit with evidence instead of a guess. | Pooled nDCG@5 ↑, Pooled recall ↑, Recall@10 (expected titles) ↑, Search time (s) ↓, Fusion time (s) ↓ |
| `rt3` | Answer context: 5 vs 10 vs 20 programmes given to the answer | Does the answer get better with more programmes, or only longer, slower and less faithful? | More context means more tokens and more chances to cite the wrong programme. | Pooled nDCG@5 ↑, Pooled recall ↑, Valid citations ↑, Semantic faithfulness ↑, Question-answer similarity ↑, Input tokens ↓, Answer time to first token (s) ↓, Answer time (s) ↓, First word (s) ↓ |
| `rt4` | Metadata for the keyword search: one field left out at a time | Which metadata fields help the keyword search find the right programme? | The field weights (title 3, people and genres 2, keywords 1.5, description 1) were set by hand. A field whose removal changes nothing can be dropped; one whose removal hurts deserves its weight. | Pooled nDCG@5 ↑, Pooled recall ↑, nDCG@10 (expected titles) ↑, Recall@10 (expected titles) ↑, Meets filters ↑ |
| `gn1` | Metadata for the answer: one group left out at a time | Which metadata does the answer model need, and does it invent facts when a field is missing? | The catalogues of the broadcasters are incomplete. This shows which missing fields hurt the answer most, i.e. which metadata is worth completing. | Valid citations ↑, Semantic faithfulness ↑, Expected facts present ↑, Question-answer similarity ↑, Similarity to the reference answer ↑, Right reply language ↑, Input tokens ↓, Answer time to first token (s) ↓, Answer time (s) ↓ |
| `pl1` | Fine-tuned FunctionGemma + gpt-oss:20b (the chat today) | How good, faithful and fast is the pipeline we built? | The reference every other pipeline is compared with. | see below |
| `pl2` | Fine-tuned FunctionGemma + Gemma 4 E4B | Can a small answer model replace the 20B one when the routing stays the same? | A small answer model needs far less hardware and is faster. This shows what that costs in correctness and faithfulness. | see below |

Groups: `dm` decision model (router), `rt` retrieval, `gn` answer generation, `pl` whole pipelines.

**The whole pipelines** (`pl1`, `pl2`) have one tag each, so you can tick which to run, and are compared together in one table: Which pipeline gives the best trade-off between correct, faithful answers and speed? This tests the design decision of the project end to end. The answers are graded by hand, blind. gpt-oss:20b doing both jobs is not a pl pipeline: it is the same pipeline as dm2's gpt-oss router variant, and its only difference from pl1 is the router, which dm2 measures, answer metrics included. Each pl pipeline is measured on:

- **Routing** Right tool ↑
- **Retrieval** Pooled nDCG@5 ↑
- **Faithfulness: does the answer stay with its sources?** Supported by the sources (hand) ↓, Valid citations ↑, Semantic faithfulness ↑, Explanation grounded ↑, No programmes cited or shown ↑
- **Fact check: is the answer true?** Correct (hand fact check) ↓, Expected facts present ↑
- **Semantic similarity (BGE-M3)** Similarity to the reference answer ↑, Question-answer similarity ↑
- **Answer quality by hand** Relevant (hand) ↓, Clear (hand) ↓, Explanation (hand) ↓
- **Reply language** Reply language (hand) ↓, Right reply language ↑
- **Speed and cost** Router time to first token (s) ↓, Answer time to first token (s) ↓, Question to answer (s) ↓, First word (s) ↓, Input tokens ↓

Every experiment's tables are also split, not run again:

- **Language:** every table split by the language of the question (da, en, de, ca)
- **Follow-up:** first turn against follow-up turns of a chat
- **Category:** by the CSV's category: title, filters, live, result, no-results, small talk ...
- **Broadcasters:** how often and how high each broadcaster's programmes are given to the answer and shown
- **Timing:** seconds per component (route, search, fusion, answer, checks) and from question to answer
- **Agreement:** how much the graders agree (weighted Cohen's kappa); aim for 0.6 or more
- **Similarity check:** whether the automatic similarities follow the hand grades (ROC AUC): can semantic similarity stand in for the hand fact check?

### The metrics, by kind

**Routing**

| Metric | Better | What it measures |
|---|---|---|
| Right tool (`tool_ok`) | ↑ | the router chose the expected tool (search or direct answer) |
| Search words F1 (`query_f1`) | ↑ | overlap of the router's search words with the expected ones |
| Filters exact (`filters_exact`) | ↑ | every expected filter and no extra one |
| Filters F1 (`filters_f1`) | ↑ | partly right filters, field=value by field=value |

**Retrieval**

| Metric | Better | What it measures |
|---|---|---|
| Meets filters (`requirements_share`) | ↑ | share of the programmes given to the answer that meet the filters |
| Pooled nDCG@5 (`pooled_ndcg`) | ↑ | order of the top 5 against the team's grades of every programme any pipeline found |
| Pooled recall (`pooled_recall`) | ↑ | share of the fitting programmes in the pool that this pipeline found (what it missed) |
| Pooled precision@5 (`pooled_precision`) | ↑ | share of the top 5 the team graded as fitting |
| nDCG@10 (expected titles) (`ranking_ndcg`) | ↑ | the CSV's expected titles in the fused top 10 |
| Recall@10 (expected titles) (`ranking_recall`) | ↑ | share of the expected titles in the fused top 10 |

**Faithfulness: does the answer stay with its sources?**

| Metric | Better | What it measures |
|---|---|---|
| Valid citations (`citations_valid`) | ↑ | share of citations that point to a programme the answer was given |
| Semantic faithfulness (`answer_programmes_similarity`) | ↑ | meaning similarity of the answer and the programmes it cites (the pipeline's own faithfulness check) |
| Supported by the sources (hand) (`human_supported`) | ↓ | every factual claim is in what the model was given; 1 yes, 3 no |
| Explanation grounded (`explanation_grounded`) | ↑ | in an explanation of earlier results: card numbers, the titles named with them and search ranks match the search details; the reason itself is the hand grade Explanation |
| No programmes cited or shown (`no_results_ok`) | ↑ | for a question nothing fits: the answer cites no programme and shows no card. It does not catch a recommendation written without a citation; the hand grade Relevant does |

**Fact check: is the answer true?**

| Metric | Better | What it measures |
|---|---|---|
| Expected facts present (`must_contain`) | ↑ | share of the CSV's answer_must_contain words in the answer |
| Correct (hand fact check) (`human_correct`) | ↓ | the facts are true (titles, years, lengths, languages, times); 1 good, 3 bad |

**Semantic similarity (BGE-M3)**

| Metric | Better | What it measures |
|---|---|---|
| Question-answer similarity (`question_answer_similarity`) | ↑ | meaning similarity of the question and the answer: does it talk about what was asked? |
| Similarity to the reference answer (`expected_answer_similarity`) | ↑ | meaning similarity of the answer and the CSV's expected_answer |

**Answer quality by hand**

| Metric | Better | What it measures |
|---|---|---|
| Relevant (hand) (`human_relevant`) | ↓ | the answer gives what was asked; 1 good, 3 bad |
| Clear (hand) (`human_clear`) | ↓ | the answer is easy to follow; 1 good, 3 bad |
| Explanation (hand) (`human_explanation`) | ↓ | an explanation of earlier results is right; 1 good, 3 bad |

**Reply language**

| Metric | Better | What it measures |
|---|---|---|
| Right reply language (`reply_language_ok`) | ↑ | the answer is in the language it should be in |
| Reply language (hand) (`human_language`) | ↓ | the answer is in the right language; 1 yes, 3 no |

**Speed and cost**

| Metric | Better | What it measures |
|---|---|---|
| Router time to first token (s) (`router_ttft_seconds`) | ↓ | the router model's time to its first token: loading and reading the prompt (Ollama's own measurement, no network) |
| Routing time (s) (`route_seconds`) | ↓ | seconds the router needs |
| Question to answer (s) (`query_to_answer_seconds`) | ↓ | seconds from the question to the written answer |
| Input tokens (`input_tokens`) | ↓ | tokens sent to the models per question |
| Search time (s) (`search_seconds`) | ↓ | seconds of both searches |
| Fusion time (s) (`fusion_seconds`) | ↓ | seconds of merging the two rankings (RRF) |
| Answer time to first token (s) (`answer_ttft_seconds`) | ↓ | the answer model's time to its first token: loading and reading the prompt with the programmes (Ollama's own measurement, no network) |
| Answer time (s) (`answer_seconds`) | ↓ | seconds the answer model writes |
| First word (s) (`first_token_seconds`) | ↓ | seconds from the question until the user sees the first word (routing and search included) |

**Router test set**

| Metric | Better | What it measures |
|---|---|---|
| Valid tool call (`parsed`) | ↑ | share of answers that are a tool call the pipeline can read |
| Right tool (`tool`) | ↑ | share with the expected tool |
| Exact call (`exact`) | ↑ | tool and every argument as expected |
| Argument F1 (`f1`) | ↑ | partly right arguments |

Faithfulness asks whether the answer stays with what it was given; the fact check whether it is true. An answer can be faithful to a wrong catalogue entry, or true without support in its sources, so both are measured. Semantic similarity is automatic and cheap; the hand grades show whether it can stand in for the hand fact check (the ROC AUC in the final results).

A pipeline several experiments share runs once. `dm1` compares the base and
fine-tuned FunctionGemma using the same questions as `dm2` and `dm3`.

**Routing and search only.** `dm1`, `dm3`, `rt1`, `rt2` and `rt4` are scored on
routing and search alone, so they are marked `answer: false` in
`config/eval.yaml`: their pipelines stop after the context is formatted (or
after the routing, for a direct answer) and the answer model never runs. That
is 13 of the 26 pipelines of a full suite. A pipeline that an answering
experiment also runs (`default` for `dm2`, `rt3`, `gn1`, `pl1`) still answers. A
turn that a later turn of the same chat builds on is always answered, so the
follow-up's router reads the same history as in the chat. Such runs have
`answer_skipped: true`; their answer scores, `titles_shown` and
`query_to_answer_seconds` are empty (not zero), a missing answer is not an
error, and the summary counts them in `answers_skipped`. Their
`total_seconds` is the time until the programmes were ready, so comparisons
of total time and tokens only pair runs that both answered or both did not.
The programmes they found still go into the pool graded by hand.
Missing reference fields are not scored. "Quick try"
runs only the first questions. From the terminal:

```sh
python -m eval.benchmark.suite --plan                     # which pipelines every experiment runs
python -m eval.benchmark.suite --experiments dm2,rt1      # only these
```

The answers of the ticked whole pipelines (`pl1`, `pl2`, `graded_experiments`)
are graded by hand; with none ticked, there are no answers to grade, only the
programme pool.

The suite checks Ollama's GPU placement before each pipeline and before saving
each answer. If a loaded model falls back entirely to CPU, the run is marked
failed with the model and endpoint in its error. Earlier answers are retained
in `raw/answers.jsonl`.

While it runs, the **catalogue is frozen** (`freeze.py`): the indexes are read
once, `python -m data.psm.build_database` refuses to change the database, the
programme guides are fetched once and never again, and the time the pipeline
treats as "now" is the start of the run (`data/clock.py`), so live TV
questions mean the same in every setup. A fingerprint of the catalogue at the
start and the end says whether anything changed anyway (`changed_during_run`).

**Timings.** Every question keeps when each component of the pipeline started
and ended (`components`: seconds from the question), the seconds per
component (`component_seconds`), the time from the question to the written
answer (`query_to_answer_seconds`) and the total. The run keeps when each
phase (loading, every experiment, every pipeline, fine-tuning, summaries)
started and ended. The page shows the phases while it runs.

**Time to first token** is measured for both models of a question:
`router_ttft_seconds` (the decision model) and `answer_ttft_seconds` (the
model writing the answer), including each router in dm1. It is
Ollama's own measurement of loading the model and reading the prompt until the
first output token, so it is the same for a streamed answer and a router's
tool call, has no network time, and compares models fairly. `first_token_seconds`
is different: from the question until the user sees the first word, with
routing and search included.

### Versions and folders

Every run is a new version with one folder that holds everything about it
(`eval/benchmark/runs.py`):

```
eval/benchmark_runs/
  index.json                    every run: version, date, status, questions, experiments, commit, graders
  v003_20261125-1004/           version 3, started 25 Nov 2026 10:04 UTC ("_quick" for a quick try)
    manifest.json               what ran: question file, its version and sha256, ticked experiments,
                                pipelines and models, settings, git commit, catalogue freeze
    progress.json, log.txt      while it runs (not committed)
    raw/answers.jsonl           every answer the moment it is scored: kept if the run stops early
    raw/results.json            every question of every pipeline, all scores and timings
    raw/runs.csv                the same, one row per question and pipeline
    grades/<grader>.json        the hand grades, one file per grader
    final/                      for the report: final.json, summary.md, tables/, heatmaps/
```

A version is never reused or overwritten: the suite refuses a run name that
already holds a run (its answers would no longer match the grades given to
it), from the page and from `--name` alike. The final results can be made
again inside a run after more grading; that only replaces the run's `final/`.
On the Jenkins deployment, this folder is backed by the Docker volume
`ebu-chat-benchmarks` on GPU Worker 2, including progress and logs. It survives
container replacement; see the cluster section of the root README for export
and migration instructions. Local runs can still be shared through git; commit
your `grades/<name>.json` when you have graded. In the report, name the version
you cite (e.g. "v003").

**2. Grade answers.** Choose your name (Jonas, Peter, Katrine or Kasper,
`benchmark.grading.graders`). The answers of the whole pipelines are graded:

| Row | Good | Partly | Bad |
|---|---|---|---|
| Correct | 1: the facts are true | 2: a small error or a guess | 3: wrong or invented facts |
| Supported by the sources | Supported: every factual claim is in what the model was given | | Not supported: at least one claim is not, even if true |
| Relevant | 1: gives what the question asked for | 2: partly, or with noise | 3: off topic, or recommends something when nothing fits |
| Reply language | Right language | | Wrong language (titles and names in their own language do not count) |
| Clear | 1: short, easy to follow | 2: understandable but clumsy or long | 3: hard to understand |
| Explanation (result questions only) | 1: matches the search details | 2: vague or partly right | 3: invents a reason |

Every row also has **Can't assess** (key n), for when the information to judge
is missing: it is counted apart, never as good or bad. The page shows the full
text the answer model was given and the language the answer should be in (the
chosen `response_language`, else the question's). With a 2 or 3, choose where
it first went wrong.

**Keys.** One row is selected (outlined): ↑ and ↓ move the selection (and
scroll), 1, 2 or 3 grade it and n is can't assess; then the next row is
selected. On a yes/no row, 1 is yes and 3 is no. ← and → go to the previous or
next answer. Clicking a button selects its row too. The same keys work on the
programme pool.

Answers and question pools are split between the four graders without shared
assignments. Each grader has a file of their own (`grades/<name>.json`), so you
can grade at the same time. With no shared assignments, agreement between
graders cannot be measured. Changing the overlap settings also changes
assignments for existing runs; saved grades remain in their files.

**3. Grade programmes.** Per question, every distinct programme any pipeline
of any experiment gave to the answer (its top `pool_depth`) is graded once, in
random order: 1 fits, 2 partly, 3 does not fit, or can't assess. This pool
scores the ranking of every pipeline, the ablations included, and it shows
what a pipeline missed that another found.

**4. Final results.** They open with the overview of the experiments that ran;
then every experiment has its own table with its own metrics, and a heatmap.
"Make the final results" (on step 1, or
`python -m eval.benchmark.final v003_20261125-1004`) writes the run's
`final/` folder:

| File | What |
|---|---|
| `final.json` | everything below, with the settings, the freeze record and the phases |
| `summary.md` | the main tables, ready for the report |
| `tables/<experiment>.csv` | per pipeline: every score with its 95% interval and count |
| `tables/agreement.csv`, `timings.csv`, `phases.csv` | agreement, seconds per component, the phases of the run |
| `heatmaps/<experiment>.svg` | every pipeline minus the base pipeline, per score |
| `heatmaps/correlations.svg` | Spearman correlation between the scores of the graded answers |

| Result | Meaning |
|---|---|
| hand grades | per criterion: mean (1 good, 3 bad), share graded 1, how many could not be assessed; several graders of one answer are averaged first |
| pooled nDCG@5, precision@5, recall | the ranking against the consensus (median) of the programme grades; the ideal is the best of the whole pool, so what a pipeline missed counts against it. An empty result list scores 0 when the pool has fitting programmes. A programme nobody could assess is left out of the list (the others move up), not counted as irrelevant. It cannot cover programmes no pipeline found |
| agreement | weighted Cohen's kappa and exact agreement, where both graders could assess the row; aim for 0.6 or more |
| similarity ROC AUC | whether each automatic similarity separates answers graded 1 for Correct / Supported from the rest |
| automatic scores | as in the tables above, including `reply_language_ok` (the answer's language against the expected one, `language.py`) |
| timings | seconds per component and from the question to the answer, per pipeline |

The grades are only combined here; the final results can be made again after
more grading, and they overwrite the earlier ones.

## The code

| File | Job |
|---|---|
| `cases.py` | reads and checks the CSV |
| `setups.py` | the setups and variants, and switching the pipeline to one |
| `run.py` | runs one question and collects what happened |
| `scores.py` | scores one run against its row |
| `stats.py` | spread, confidence intervals, McNemar |
| `summary.py` | the tables |
| `report.py` | writes the JSON and CSV with the settings |
| `language.py` | which language an answer is written in (the automatic reply-language check) |
| `freeze.py` | freezes catalogue, programme guide and clock while a run goes |
| `suite.py` | every experiment in one run, with progress and phases |
| `grading.py` | the benchmark page's grading: blind answers and programme pools, per grader, with agreement |
| `final.py` | the final results: hand and pooled scores, heatmaps, timings |
| `labels.py` | reads the hand labels from the CSV back |
| `__main__.py` | the command line |


## Component benchmarking and review

The existing `eval/cases/benchmark.csv` is the question-and-answer file. Its
optional reference answers, expected routes, filters and graded titles are
checks, not labels for each model's output. Add catalogue-verified cases and
refresh them when the catalogue changes. Live questions need time-specific
references. Missing cells are not scored.

Use `--retrievers bm25,dense,hybrid` to compare retrieval on the same cases.
The ranking scores are TREC-style measures, not a run of the TREC dataset:
`ranking_ndcg`, `ranking_precision`, `ranking_recall` and `ranking_hit` use
the configured fixed `dcg_k` (10 by default). Precision divides by k, including
empty positions. Recall is relative to the listed positive title labels, not all
relevant programmes in the catalogue. Title substring labels can match multiple
programmes and incomplete judgments can penalize valid results; use the dashboard's
programme-level human judgments for a fuller retrieval evaluation. `found_*`
uses the number of programmes passed to the answer and can have a different k.

The summary's `tool_ok` is router accuracy; `tool_error_rate` is the share of
cases with an expected tool that selected another or produced no tool, including
failed runs. `error_rate` is the share of all runs reporting an exception either
in the graph or while collecting page/metric data; it is not a quality error rate.
Each score has a `_n` denominator. Filter exact/F1 and requirements share measure
separate routing and filter outcomes.

To assess generated answers, review the **output CSV**, separately for each
variant and repeat. `human_label` is `correct`, `partial` or `wrong` against the
question and verified reference; `answer_error_rate` counts partial and wrong
among labeled rows. Fill `faithfulness_label` as `supported` only when every
checkable factual claim is supported by the saved `evidence` context; use
`unsupported` when any claim lacks support or contradicts it, and
`not_applicable` when there are no checkable claims or no suitable retrieved
context. Inspect uncited claims too and explain decisions in `faithfulness_notes`.
For direct answers and follow-ups the retrieved context may be absent: use
not_applicable unless the necessary evidence is actually recorded. The saved
context is the programme text passed to generation, not independent proof that
catalogue metadata is true. Reviewers should check the output and evidence, not
copy labels from the input cases. Then run:

```sh
python -m eval.benchmark.labels eval/results/benchmark_<time>.csv
```

The resulting `_labels.json` reports correctness, error rate, supported-answer
share and denominators by variant, plus ROC AUC of answer–programme similarity
against supported/unsupported labels when both classes exist. AUC and human
shares are unavailable without labels; record an unbiased review sample and its
size. Embedding similarity and valid citations are diagnostics, not correctness
or faithfulness judgments. The review is answer-level, so one unsupported claim
makes an answer unsupported; it is not a claim-level faithfulness percentage.


## Benchmark validation (25 November 2026)

The 200-question template separates hard constraints from search text with
`expected_filter_scope=constraints`. A correct optional title/search term is
not an invented hard filter; unrequested cast, audio, subtitle, duration etc.
still count as extra constraints. CSVs without the scope column keep strict
scoring (`all`). This does not certify the topic or title as correct: retrieval
and manual answer grades still evaluate those.

Four bilingual direct-question pairs were replaced to remove six exact matches
to the current generated training split. Before standard-suite inference,
`raw/training_separation.json` records exact normalized overlap against current
generated training/validation examples and saved `finetune/data/train.jsonl`
and `val.jsonl`, if available. Any overlap aborts. Missing actual training files
are explicitly reported; the generated check alone does not prove that a
deployed model never saw an example, nor does it detect semantic paraphrases.

DM1 uses the same FunctionGemma prompt, call parser, role, output budget and
rules setting for both weights. A missing trained model fails instead of
silently evaluating the base model twice. The production chat is unchanged.

Live questions are dated once at run start. The nearest matching time on that
date is selected from the frozen guide, including requested subtitles/audio and
maximum duration, and is written into the question and its expected filters.
`raw/live_evidence.json` preserves the matching event records, identities,
channels, times and timezone per question. A case without a verified match is
listed in `missing_positive_cases`, marked in `raw/cases.json`, and reported in
the log. The run continues with the original question and without treating the
missing evidence as a negative label. Review those cases when interpreting results.
All pipelines within a run share those same dated cases and frozen guide.

Empty visible model answers are retained verbatim and counted as errors, even
when the API returned successfully. There is no silent retry or replacement
answer.

## Explicit model-output failures

A missing/invalid router call raises `invalid_router_output`; it is not treated
as a successful `llm_answer` decision. A completed stream with no visible text
raises `empty_model_response`, and a stream ending without its completion event
raises `incomplete_model_stream`. Thinking is counted separately and never used
as a substitute answer. These checks do not change model weights, prompts,
thinking settings or output budgets, and do not retry requests.

Failed questions remain benchmark rows. They preserve the last successful
route, source context, retrieved programmes, component timings and token usage.
`error_code`, `error_details`, `router_raw`, `router_parsed` and `router_response` distinguish a
router failure from an answer-model failure. No failed response becomes a
conversation-history turn. The interactive UI reports an error and retains the
same diagnostic fields in its execution trace.

The diagnostic on 25 November reproduced an empty base FunctionGemma response
at both 96 and 512 output tokens, ending with `stop`, while the fine-tuned model
returned a valid search call at both budgets. In six separate GPT-OSS calls
(three fixed seeds, each with `think=False` and `think=low`), the direct-answer
prompt for a catalogue request with no source context produced thinking only,
ending with `stop`. This establishes the failure chain, not a general cause of
empty output inside the model/server. Keep these failures visible when comparing
routers; successful parsing or a nonempty answer alone does not establish that
the selected tool or the answer's facts are correct.
