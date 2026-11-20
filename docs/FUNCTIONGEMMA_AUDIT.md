# FunctionGemma performance audit

This extends the existing router evaluator and Router evaluation panel. It does
not train, publish, replace or download models, run retrieval, change routing
rules, or deploy the UI. Work is on `evaluation/functiongemma-performance`.

## Run

Use the project environment, an existing installed router model, and cluster/VPN
access. A database rebuild or programme catalogue is not required.

```sh
python -m finetune.evaluate --cases eval/cases/functiongemma_bilingual_v1.json --repeats 3
```

The default model is from `config/decision.yaml`. `--ollama NAME` selects another
already-installed model. Audit mode rejects `--local` and `--rules`: every case
already measures raw output and the actual production rules in one model call.
`--limit N` selects the first N **pairs**, not N individual questions. Start with
`--limit 5` for a quick check. `--warmup 1` is the default; warm-up calls are saved
but excluded from scores and latency distributions. `--output PATH` optionally
sets a new report filename. Existing output is never overwritten.

Each run produces `finetune/output/eval_audit_<run-id>.json` and a flushed JSONL
journal, so results completed before an interruption remain available. Reports
in `finetune/output/eval_*.json` or `eval/results/router/eval_*.json` appear in the
existing UI under **Overall results → Router**. For a Docker UI, copy/mount the
report into one of those directories; checking out code alone does not transfer
local run results. No new Jenkins configuration is necessary to run the command.

## Gold questions

The versioned JSON contains 25 Danish/English pairs with expected calls, category,
rationale and explicit text-review concepts. It covers tool choice, topics,
names, source, audio, subtitles, maximum duration and guide requests. Age and
geoblocking are excluded. Historical regression cases are labelled.

These are diagnostic cases, not a certified unseen benchmark. The runner checks
exact overlap with locally available seed, train and validation files and records
missing files. It cannot certify independence from an unavailable deployed
training dataset. An exact text non-match also does not establish independence
from training templates. Review the initial authored gold with the group before
using its figures as final report claims. Keep test cases out of future training;
if a case is deliberately used for training, label it as a regression thereafter.

## What the numbers mean

- **Parsed / Tool / Exact / Precision / Recall / F1** retain the existing lexical
  evaluator definitions. Exact compares all argument names and normalised values.
  Argument F1 can be high with a wrong tool; it is not total routing accuracy.
- **Valid call** checks known tools/fields and parsed values against the current
  schema, including numeric ranges. This is validation of the parsed application
  representation, not of native JSON types: the shared Ollama adapter serialises
  numeric values into strings before parsing. Numeric strings are accepted.
  String-format hints are not closed enums: this metric alone does not certify
  that a language code, genre or other string has the intended meaning.
- **Correct structured requirements** compares the tool and all arguments except
  free search-text fields `query`, `genres`, `keywords`, `description`. Missing,
  extra and changed structured fields are listed. Title, cast and director remain
  explicit requirements. Known channel aliases resolve using the application's
  configuration; live values use its time normaliser. No arbitrary synonyms are
  guessed. Unsupported semantic requests should be marked for review, not silently
  forced into unrelated fields.
- **Meaning review** explicitly checks omitted topics/genres and unexpected search
  text against the original request. No cosine similarity is used as truth. Without
  a required review, no overall requirements-plus-topic accuracy is shown. A known
  structured mismatch is already incorrect; topic review cannot rescue it.
- **Pairs** show agreement of structured intent separately from both versions being
  correct against gold. Matching errors do not count as correctness. These pair
  figures do not prove that free-text search terms are semantically equivalent.
- **Rule effects** compare raw calls with final calls from that same inference.
  They include parsing/fallback effects, not just one named rules function.
- **Latency** shows successful model operations and total routing separately, with
  median and nearest-rank p95. Timeouts remain failures in correctness denominators
  and are not silently included as successful response times.
- **Stability** checks normalised calls across repeats. Repeated calls are not
  independent new questions; three repeats of 50 questions are 150 trials, not 150
  distinct gold examples. The alternating language order reduces fixed ordering
  effects but does not control all shared-server contention.

## Review free-text meaning without new model calls

Create a JSON file tied to the exact source report:

```json
{
  "run_id": "the source run ID",
  "source_sha256": "SHA256 of the exact source report bytes",
  "reviewer": "reviewer name and review status",
  "judgments": {
    "FG05_da#1": {
      "raw": {"correct": false, "reason": "Documentary intent was dropped"},
      "final": {"correct": false, "reason": "The rules did not restore it"}
    }
  }
}
```

Review keys contain case ID and repeat number. Every judgment needs an explicit
boolean and explanation. Preserve each original report; write a new reviewed one:

```sh
python -m finetune.router_audit --input finetune/output/eval_audit_RUN.json --reviews review.json --output finetune/output/eval_audit_RUN_reviewed.json
```

The UI shows review coverage and individual judgments. Interpret any summary
in light of who reviewed it; an assistant's initial assessment is not independent
human adjudication. Two readers can resolve disagreements before final evaluation.

## Reproduction and tests

The report records commit, dirty state, source/config hashes, dataset SHA256,
installed model digest, prompt, schema, generation parameters, Python/platform,
clock/timezone, errors, every question and before/after route. Model digest is
checked again at the end; a changed model invalidates a controlled comparison.
This records conditions; it does not guarantee bit-identical GPU results.

```sh
python -m pytest -q
node --check ui/static/dashboard.js
```

The only production-router change is additive tracing: raw output and a copy of
the parsed route are captured before post-processing, including rule failures.
No router decisions or model settings are changed.
