# Answer language: first implementation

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

An isolated cluster probe will validate Danish/English generated answers with
both backend choices plus direct answers. Deployment and broader multilingual
acceptance must be distinguished from this initial probe.
