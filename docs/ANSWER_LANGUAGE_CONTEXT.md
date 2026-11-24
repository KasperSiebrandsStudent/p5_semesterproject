# Answer language with multilingual catalogue context

## Confirmed failure

On 24 November 2026, the live Dream Scenario request returned predominantly
German prose despite `response_language=da`. The heading remained Danish.
The model was `gemma4:e4b`; the request had reached the answer pipeline with
the correct selected language. This was a fresh answer, not a recorded demo.

## Change

Use a native-language presentation instruction at the start of the system
prompt and repeat it after the catalogue text and history summary in the
current user message. Explicitly retain programme titles, person names,
URLs, citation IDs, facts, numbers and uncertainty.

Pass the selected language to the low-level model call for catalogue answers,
direct answers and translation of locally generated fallback text. Record it
on the model operation so later traces identify which language was requested.

The change does not rewrite the query, catalogue records, conversation history
or search filters. Calls without a selected language retain their old payload.
There is no additional model request or automatic language detector.

## Verification

125 relevant Python tests pass. Regression tests inspect the actual Ollama
message sequence, including German source text and prior German answers, for
Danish, English and German. They check that the final language instruction
follows the source text, citations remain unchanged, only one model request
is sent and invalid languages are rejected before a request.

Controlled model smoke checks used one held context reconstructed from the
five programme cards in the failed run. This is not a rerun of live retrieval
or a reproduction of every original prompt field. With the same context,
both old-prompt Danish trials returned predominantly German. Nine fixed
trials used the selected language overall: four Danish, two English and three
German, including prior German history and requests whose language differs
from the selected output language. Every fixed trial retained the same set
of five citation IDs. These calls took 2.62–5.49 seconds; the small sample is
not a latency benchmark.

## Limits and separate findings

Prompt reinforcement does not guarantee perfect translations or factual
accuracy. Some Danish trials still copied the source term “Spielfilm” or
misspelled it as “spiefilm”. Unknown years appeared as “(?)” and some answers
made availability claims that this test did not validate. Citation-ID
preservation alone does not establish factual correctness.

The original request was routed as a description search rather than an exact
title lookup. That is a separate routing issue; this patch preserves retrieval
behaviour and therefore does not remove unrelated retrieved programmes.

The patch is prepared on `fix/answer-language-context`. Deployment was
authorized on 24 November: push/merge to main, let Jenkins deploy without a
database rebuild or model reload, then verify the running image and a fresh
Danish Dream Scenario response.
