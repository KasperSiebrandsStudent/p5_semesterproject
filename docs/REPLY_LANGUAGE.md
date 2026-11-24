# UI and reply language

Branch: `ui/three-language-menu`, based on main `c88e1ea`.

The language selector at the bottom of the left sidebar controls both ordinary
chat UI copy and newly generated answers. It offers **Dansk**, **English** and
**Deutsch**, plus Automatic. A manual choice is saved in this browser and always
wins over IP detection, including when the IP response arrives later. Selecting
Automatic removes the override. Previously saved choices outside these three
languages are ignored and Automatic is used.

## Automatic selection

1. Reuse the existing client-side ipwho.is lookup to suggest a supported language
   for the public IP country: Denmark → Danish; Germany/Austria/Liechtenstein/
   Switzerland → German; mapped English-speaking countries → English.
2. If lookup fails, or the country has no supported default, use the first
   supported browser language (regional codes such as de-DE are understood).
3. Fall back to English if neither gives a supported language.

The country lookup requests only success, country_code and message. It receives
no questions or chat history. VPN egress can influence the suggestion. A country
is only a language hint, not evidence of a person's preferred language. In
particular, the German default for Switzerland is only a default within this
three-language UI; French/Italian preferences need a manual supported selection.
Built-in defaults remain usable if the language-settings endpoint fails.

Playback country stays separate. Selecting a playback country for availability
filtering does not change the language; the initial public-IP country is used for
the automatic language suggestion. Language is not an audio/subtitle filter.

## What changes on screen

`ui/static/i18n.js` contains fixed Danish/German translations with English source
copy as fallback. `language.js` selects the language, sets the HTML lang attribute
and notifies the chat to redraw its controls. No translation service or extra LLM
call is used for menu labels.

Translated: history controls, country/language preferences, country names,
welcome copy and example buttons, composer, assistant notice, programme-card
labels, search explanation/actions, local follow-up answers and filter checks.
The header's **Overall results** button and the corresponding dialog heading
are translated. The pipeline inspector heading, introduction, action buttons,
six stages, explanatory copy, status text and flowchart follow the same language.
An idle inspector and an already running/completed question both refresh when
the language changes. The current question remains the inspector title.

The Overall results dashboard is also localized: tabs, introductions, grading
options and actions, metric explanations, run summaries, router comparison,
confusion-matrix captions and empty/loading/save messages. Friendly captions in
technical-detail tables follow the language too. The browser-tab title is localized.

ECHO/EBU branding and the collaboration line retain their existing text.
Recorded trace keys, raw model output, metadata values, queries, source/tool
identifiers and model names are not translated. Metric acronyms such as nDCG,
MRR, BM25 and RRF remain recognizable. Colours and CSS layout are unchanged.

A dashboard language change redraws cached data without refetching it or
recomputing/saving grades. Current numeric grades, active retrieval method,
selected dashboard tab, selected run and router model stay selected. An
in-flight save stays disabled even if its button is recreated; failed saves
retain the grades for retry. The saved IDs, numeric grades and metrics are
unchanged by the language selection.

Questions, original programme titles, catalogue descriptions, URLs and citation
IDs are not rewritten by the UI. Source descriptions on programme cards remain
in their source language. The generated answer prose and descriptions in that
prose follow the selected reply language. Changing the selector updates UI labels
immediately but does not regenerate earlier model answers. Local deterministic
follow-up explanations can be redrawn without a model call.

## API and pipeline

`GET /api/response-languages` supplies the three supported languages and country
mapping. `POST /api/questions` accepts an optional canonical `response_language`
(da, en, de). Other explicit languages are rejected with HTTP 400; clients that
omit the field retain their previous behaviour. This narrows the previous
14-language API to the requested three languages.

The existing preference flow through Jobs, graph state and answer generation is
reused. It never becomes FunctionGemma input or catalogue audio/subtitle filters.
Direct, catalogue, no-result and appended-live-listing answer paths retain their
existing language handling. Prompts preserve original programme titles, names,
URLs and citation IDs. Normal answer generation adds no extra model call.

Recorded demos keep recorded answer text and language; they do not test fresh
model generation. Their translated example buttons retain the original recorded
question so the same replay is selected.

## Verification — 24 November 2026

- 56 Python tests passed: language/API, chat pipeline, demo and filter audit UI.
- 41 JavaScript tests passed after the language review: IP/browser/fallback precedence, persistence, exactly
  three menu languages, translated renderers, escaping and preserved source data.
  Pipeline-specific cases cover all three overview languages, idle and running
  language changes, retained query values, flowchart labels and script order.
  Dashboard cases cover translated grading controls, retained grades/method and
  exact save payload, disabled in-flight save, failed-save recovery, preserved
  raw model/tool identifiers and selected run/tab without new requests.
- After pipeline localization, the 33 chat-pipeline/demo Python tests passed again.
- Browser checked all three menus, German persistence after reload, Enter
  submission, translated programme actions and local explanations, and preserved
  branding. The final check also covered the translated dashboard tabs. Manual
  playback country survived a language change.
- Three real direct-answer calls through the graph on the existing cluster model
  (gpt-oss:20b) answered the same English request in Danish, English and German.
  These are language smoke checks, not a retrieval-quality benchmark. The router
  was fixed to direct-answer for this check; no catalogue/index was changed.
- The earlier browser check used the fallback after an unavailable IP lookup.
  In the final dashboard check the real lookup succeeded and Automatic (Dansk)
  was observed for IP country Denmark. IP precedence/delayed responses are also
  covered with mocks.
- Browser dashboard verification used disposable, in-memory fixtures on a
  loopback-only server: Danish/German/English views, keeping a grade and the
  BGE-M3 tab across a language change, and a successful local test save. This
  did not write to shared evaluation results or call cluster models.

From the repository root, using the p5 environment:

```sh
python -m pytest tests/test_response_language.py tests/test_chat_demo.py \
  tests/test_chat_pipeline.py tests/test_filter_audit_ui.py -q
node --test tests/ui_reply_language.test.cjs tests/ui_menu_language.test.cjs \
  tests/ui_pipeline_language.test.cjs tests/ui_dashboard_language.test.cjs \
  tests/ui_translation_catalogue.test.cjs
python -m ui.server --demo --port 8773
```

## Language review — 24 November 2026

The original 577 Danish/German catalogue entries were reread for natural wording
and grammar. The Messi example now uses an idiomatic sports reference in both
languages; it still requires the system to infer the sport. Its English display
copy is capitalized. The canonical recorded question and programme data are
unchanged.

Expanded technical details now translate trace-step labels, operation names and
status text at render time. Canonical English labels still drive stage matching
and are retained in stored traces. All backend STAGE_STEPS labels have Danish
and German display translations. Semantic faithfulness is labelled semantic
agreement with sources, not factual verification.

Other corrections include the router question, ranking-step references, filter
check explanations and singular/plural citation messages. The original English
fallback remains for unrecognized diagnostic data and model/tool identifiers.

41 JavaScript tests and 39 relevant Python tests passed after the review. New
checks cover expanded trace rendering, unchanged source records, display-label
coverage, all marked HTML/literal UI keys, placeholder preservation and balanced
inline markup. The corrected Danish and German trace disclosures and the example
copy were also checked in the local UI.

No new dependency, model download, index rebuild or Jenkins change is required.
Deployment of this combined branch is tracked in PROJEKTSTATUS.md.

## Main integration — 24 November 2026

Integrated main through `1ec1822`, including Kasper’s ZDF/metadata commit
`9f898dc`. The merged card renderer retains ZDF, availability start dates and
subtitle presence without inventing a subtitle language. New labels and the
three-provider pipeline description have Danish and German translations.
Token totals retain main’s cached-input accounting: cached input is already
included in input, and output-only reports remain visible.

The combined version passes 127 Python tests (PSM data, availability,
executions, finetune, chat/API and language) and 44 JavaScript tests. Three new
renderer regressions cover the merged programme fields, cached token totals
and missing-input/output-only metrics. No database rebuild or model reload is
required for the UI integration. The full-catalogue `limit: null` setting from
main is retained.

## Recorded demo clarification and dynamic filter labels

The loopback demo (`--demo`, port 8773) replays stored answers. It does not run
a model or translate a recorded answer when the language menu changes. Every
replay now explains that its answer keeps the original language and its
programme times are historical. Use the cluster UI at
http://172.24.198.44:8766/ (VPN) for fresh language-controlled answers.

Structured filter labels are localized from `field` and `value` through one
shared renderer, both on programme cards and in the inspector/follow-up
explanations. The canonical recorded `wanted` strings, comparison operators,
unknown metadata, programme titles and source descriptions are preserved.
Unknown legacy requirements without structured values retain their recorded
text. This changes presentation only, not filter matching or audit results.

Verified on 24 November: 49 JavaScript tests, 20 Python demo/language tests,
Danish/German browser replay checks and one live ARD request in Danish from an
English question (5.11 seconds). The live check confirms language handling; it
does not establish the factual accuracy of every generated sentence.
