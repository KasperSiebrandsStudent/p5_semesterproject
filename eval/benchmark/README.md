# Benchmark

Runs a CSV of questions through the same graph as the chat and scores every
answer. Needs the school network or VPN.

```sh
python -m eval.benchmark                                  # the chat as it runs today
python -m eval.benchmark --setups default,gpt_oss,small   # three pipelines on the same questions
```

## The questions: a CSV

Start from `eval/cases/benchmark.csv`. Only `question` is required; an empty
cell is not checked.

| Column | Example | Meaning |
|---|---|---|
| `id` | `usedom` | unique name of the row |
| `question` | `Is there a crime film from Usedom?` | what the user asks |
| `language` | `da` | the summary is split by it |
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
| A quick try | `--limit 5` |

FunctionGemma before/after fine-tuning is measured on its own test set by
`python -m finetune.benchmark` (finetune/README.md).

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
| `no_results_ok` | for `expected_no_results`: the answer cites nothing |
| `explanation_grounded` | for a question about earlier results: share of rank claims ("#3", "number 2") found in the search details |
| `path` | direct_answer, search or no_results: the way through the graph |
| `rewritten` | the follow-up step rewrote the question |

Times: `total_seconds`, `follow_up_seconds`, `route_seconds`, `search_seconds`,
`fusion_seconds`, `answer_seconds`, `check_seconds`, `first_token_seconds`
(what the user waits for), `llm_wait_seconds`. Counts: `llm_calls`,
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

## Manual fact check

Open the `.csv` of a run, fill in `human_label` (`correct`, `partial`, `wrong`)
and `failure_category` for the answers you check, then:

```sh
python -m eval.benchmark.labels eval/results/benchmark_<time>.csv
```

It prints the share of correct answers per variant, the failure categories,
and how well each similarity score separates correct answers from the rest
(ROC AUC). That shows whether mean semantic similarity can stand in for
fact checking.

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
| `labels.py` | reads the hand labels back |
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
