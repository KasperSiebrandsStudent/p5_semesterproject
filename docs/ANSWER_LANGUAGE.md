# Answer language: first implementation

Update on `ui-prototype`: real preview testing exposed a Danish/Swedish
confusion. That branch extends the initial prompt-only policy with seeded local
language detection and an explicit target language. See `UI_PROTOTYPE.md`.
The historical six-case probe below describes the earlier implementation.

Branch: `user-input-language`, based on `ui-kasper-integration`.

Both catalogue answer generation and direct answers now share a system-level
instruction to write prose and availability/missing-data caveats in the language
of the original question. The original input is already passed to both paths
and is retained. Audio/subtitle filters, provider names and foreign catalogue
text must not determine answer language. Titles, citations, identifiers and URLs
are preserved. Ambiguous title-only input has a Danish fallback.

The answer model infers language within the existing call. This is a prompt
policy, not a deterministic language detector or a guarantee of compliance.
Trace metadata explicitly records `language_inference: answer_model`, with no
fabricated detected-language code. There is no automatic translation/retry call.

No UI, catalogue-card description translation, 3Cat title cleaning, routing,
index configuration, scheduled publisher or live service configuration is
changed. Empty retrieval responses still use the existing no-hits behavior;
this change concerns generated answers. The description translation switch and
explicit language metadata/UI are later work.

Automated validation: 197 tests passed in PSM mode, excluding the separate
legacy movie-rating suite. Added model-boundary tests cover Danish, English,
German and Catalan original input, both answer paths, citation preservation,
existing caveat instructions and request-local trace metadata. These tests mock
the model and do not establish actual multilingual generation quality.

An isolated cluster probe of code commit `76e5dbc685fb4d1e0e198e2e6154e754570fb7b8`
completed six real model calls. Manual review found the intended Danish/English
prose in all six answers, with original German programme titles retained:

| Path | Danish elapsed | English elapsed |
| --- | --- | --- |
| BM25 catalogue pipeline | 19.33 s | 21.69 s |
| Hybrid backend catalogue pipeline | 25.30 s | 28.63 s |
| Direct answer generation | 3.34 s | 3.17 s |

Catalogue probes requested ARD/German-audio/under-30-minute programmes.
Source, audio and duration checks passed, and citation checks found no unknown
IDs or uncited titles. These were filter-only requests: the hybrid backend
correctly used its lexical filter-only path, not query embedding. This tests
the shared answer language path, not semantic hybrid retrieval quality. Direct
probes exercised `handle_direct` explicitly, not the router's route choice.

The six-case result is a focused smoke test, not broad multilingual assurance,
a full factual/relevance evaluation, or a controlled latency comparison.
Mechanical results are at
`/home/daki/p5-catalogue-ui/evaluations/input-language-76e5dbc/report.json`;
manual language review supplements that report's pending language-review field.

Historical status at that initial probe: no live service was switched, and the UI
was on `a1a0633`, using the
existing compatible source/index release `20261112T084333Z-aefc41f1155b`.
No index fingerprints were bypassed or edited. Deployment of this branch and
broader paired-language acceptance remain separate next steps.
