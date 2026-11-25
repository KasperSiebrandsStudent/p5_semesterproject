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

## Grading by hand: 1 good, 2 partly, 3 bad, or can't assess

Start the chat server (`python -m ui.server`, or `--demo` if you only grade)
and open `http://127.0.0.1:8765/grade` (also linked under Overall results).
Pick a benchmark run, write your name and grade. Every click is saved at once,
in `eval/results/grades/<run>/<your name>.json`, so graders never overwrite
each other and you can stop and go on later.

The page shows the full text the answer model was given: for a search, every
programme exactly as it went into the prompt (description, audio and subtitle
languages, channel and broadcast times when they exist); for a question about
earlier results, the earlier answer with its search details. It also shows the
language the answer should be in: the reply language chosen in the chat
(`response_language`), or, when none was chosen, the language of the question.

For every answer you grade:

| Row | Good | Partly | Bad |
|---|---|---|---|
| Correct | 1: the facts are true | 2: a small error or a guess | 3: wrong or invented facts |
| Supported by the sources | Supported: every factual claim is in what the model was given | | Not supported: at least one claim is not, even if it happens to be true |
| Relevant | 1: gives what the question asked for | 2: partly, or with noise | 3: off topic, or recommends something when nothing fits |
| Reply language | Right language | | Wrong language (titles and names in their own language do not count) |
| Clear | 1: short, easy to follow | 2: understandable but clumsy or long | 3: hard to understand |
| Explanation (result questions only) | 1: matches the search details | 2: vague or partly right | 3: invents a reason |
| Each programme given to the answer | 1: fits the question | 2: right topic, misses a requirement | 3: does not fit |

Every row also has **Can't assess**, for when the information you need to judge
is missing (no description, no sources for small talk …). Missing data is not
forced into a good or bad grade: it is counted apart and left out of the means,
the shares and the agreement.

With a 2 or 3, choose where it first went wrong (routing, filter, synonym,
ranking, invented facts …). The page hides which setup wrote the answer and
shuffles the order per grader, so you grade blind; "Show the setup" reveals
it. Routing and the automatic scores stay hidden until every row of the answer
is graded, so they do not steer your grades. Keys: 1 2 3 grade the next open
row, n is can't assess, arrow keys move between answers.

How to do it:

1. Two people grade the same first 20 answers, each on their own.
2. Open Summary: look at "Do the graders agree?". With a kappa below about 0.6,
   talk through the answers you disagree on, sharpen the rules above, and grade
   again.
3. Then split the rest between you (30-50 answers per setup is enough).

The Summary tab, and `python -m eval.benchmark.grading eval/results/benchmark_<time>.json`
(which also saves `benchmark_<time>_grades.json`), give per setup:

| Result | Meaning |
|---|---|
| mean grade, share graded 1, can't assess | per row; lower mean is better; for the two yes/no rows, share graded 1 is the share supported / in the right language |
| human nDCG, fitting | the order and share of fitting programmes, from your programme grades (1 -> gain 2, 2 -> 1, 3 -> 0). This is the ranking among the programmes you judged: it does not measure whether the search missed other relevant programmes (the `ranking_*` scores against `expected_titles` cover that) |
| agreement | same grade and weighted Cohen's kappa between graders, where both could assess the row |
| similarity ROC AUC | whether the automatic similarity scores separate answers graded 1 for Correct from the rest; if high (about 0.75 or more), the automatic score can stand in for the hand check on the rest |
| failures | how often each failure category was chosen |

`human_label` in the CSV with `python -m eval.benchmark.labels` still works
for a quick check in a spreadsheet.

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
| `grading.py` | the grading page's data: answers to grade, saved grades, summary and agreement |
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
