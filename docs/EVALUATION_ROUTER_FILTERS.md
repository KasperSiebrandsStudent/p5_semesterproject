# Repeatable Danish/English router and filter checks

The versioned questions and expected filters are in `eval/cases/router_filters_v1.json`:
four pairs, eight requests. Source, audio and subtitle cases use the current tool
schema. Duration cases are kept as explicit schema gaps until the group agrees
on the argument contract. These cases are evaluation data, not fine-tuning data.

The questions concern structured requirements. They do not require the old V3
programmes, which are absent from the small UI catalogue. Free-text query content,
ranking and generated answer correctness are not scored by this check.

## Run

Use the project's Conda p5 environment and dependencies. Supply a JSON list of
programme payloads as `--snapshot`, with native `id`, `source` and metadata.
The runner does not connect to, change or rebuild the database.

```sh
# Offline: inspect an existing capture again with the same expected filters.
python -m eval.router_filters --replay capture.json --snapshot records.json --output results/replay-1

# Live: only an already installed model is used. No training, pull or fallback.
python -m eval.router_filters --model functiongemma:latest --snapshot records.json --output results/base-1
python -m eval.router_filters --model functiongemma-p5:latest --snapshot records.json --output results/trained-1
```

Live inference uses the cluster Ollama host from `config/llm.yaml` (VPN required).
Override with `--host` if needed. Reuse the same snapshot and case file for model
comparisons. Each output directory must be new, so earlier results stay intact.

## What the report separates

1. Raw model output and the parsed decision before the router's extra rules.
2. The effective route and expected filters after those rules.
3. Arguments actually accepted by `build_filled` and the tool schema.
4. Filter execution over the whole frozen snapshot, without search text or top-k.
5. The same filter code with known correct arguments, isolating it from model errors.

`report.json` includes original questions, expected filters, raw output, routes,
traces, accepted arguments, evidence rows, model digest, case/snapshot hashes and
hashes of the relevant code. `report.md` is the readable review.

Match, violation and unknown are reported separately. Empty results have undefined
compliance. Recall refers only to known matching records in this snapshot; it is
not a general relevance score. Errors remain in the supported-case denominator.
Requests for unsupported schema fields are listed separately and do not count
as model failures in the primary supported-case score.

## Baseline and limits

On 18 November, the observed untrained `functiongemma:latest` plus the router's
rules produced the expected filter combinations for 2 of 6 supported-schema
requests. Two more requests concerned duration, absent from the tool schema.
The Danish/English subtitle pair differed because the English version acquired
a cast filter. Equal outputs for the other pairs are not proof of correctness:
both language versions can lose the same requirement.

The test is deliberately small. There were no exact question overlaps with the
current committed finetune train/val/test files at main `87c9729`, but it is not a
broad held-out benchmark. If these cases are used to train or repeatedly tune the
router, use fresh independent cases for the final evaluation. Coordinate changes
to Gemma training data, prompts and schema with the training owner.

No fine-tuning files, router rules, retrieval ranking, shared UI or Jenkins
configuration are changed by these evaluation tools.

Live reports also record generation settings, prompt/tool-schema hashes and a
flag for uncommitted working-copy changes. Compare these before interpreting a
score difference. A saved older capture may lack some of these fields; replay
keeps them unknown rather than inventing provenance.
