# Request trace in the catalogue UI

The dashboard's **Request trace** follows one question through the actual pipeline. It updates through the existing job polling endpoint, alongside the terminal-style steps and timings. Each question has its own request ID. **Download trace JSON** exports that request's current trace, with code/catalogue metadata after completion.

The stages show:

1. The original question, without rewriting.
2. FunctionGemma's parsed tool call, captured before routing rules modify it.
3. The applied route, including query text, filters and fallback override.
4. The search fields actually passed to the retrieval backend.
5. The exact text supplied to the query encoder, only when it is called.
6. The executed retrieval mode and result counts by provider.
7. Candidate programme IDs/titles passed forward after merging.
8. The original question, optional rewrite argument and short-reference programme context actually supplied to answer generation.
9. The selected answer language, generated answer length and citation checks.

**Inspect fields** expands the structured values. Expanded sections remain open during polling. Empty search text means a filter-only request; a missing embedding stage means the encoder was not called. No-hit and invalid-search outcomes are explicit. Errors preserve the most recent trace rather than replacing it with another question's data.

The legacy step named **LLM rewrite** precedes **Write answer**. It is not an additional retrieval rewrite. The trace shows the actual answer-model input instead of implying another search took place.

The JSON projection has `schema_version: 1` and an `events` array. Event identifiers are stable within one request. `at_seconds` is the **start time of the containing pipeline step**, not an exact timestamp of the individual field update. Existing 14-step names/numbers are unchanged.

Only application inputs/outputs are exported. The projection excludes raw model output, model thinking, system prompts, credentials and embedding vectors. Catalogue context comes from the existing answer-context allowlist, not raw harvested metadata. Values render as literal text in the browser.

Instrumentation is confined to the UI worker, its public projection and a snapshot of the parsed router call. It does not change routing decisions, search payloads, ranks, source files, Qdrant collections, harvest jobs or publication pointers. Existing hybrid implementation fingerprints stay intact.

Validation covers proposal-versus-applied-route snapshots, exact embedding input, pass-through retrieval and model calls, filter-only/failed/direct paths, public field selection, live rendering/reset and keyboard submission. Cluster smoke runs must verify both BM25 and hybrid against the pinned catalogue before activation.
