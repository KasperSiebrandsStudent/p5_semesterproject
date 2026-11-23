# Reply language in the chat

Branch: `ui/ip-answer-language`, based on main `d1b5311`.

The English UI now has a **Reply language** dropdown at the bottom of the left
history sidebar, below the playback-country selector. Its default is Automatic; choosing one of the 14 supported
languages overrides the suggestion and is saved in the current browser.
Choosing Automatic removes that saved override. Country and reply language are
grouped in one compact block with one shared hint; control-specific status
descriptions remain available to assistive technology.

## How Automatic works

The existing client-side `ipwho.is` country lookup is reused even when a
playback country was previously selected manually. Only success, country code
and an error message are requested. The service sees the public IP; questions
and chat history are not sent to it. VPN egress can affect the country.

`models/response_language.py` defines the supported languages and country
mapping. Denmark suggests Danish even with an English browser. For countries
with multiple mapped languages, a matching browser preference breaks ties;
otherwise the first configured language is selected. IP country is a suggestion,
not a reliable identification of an individual's language.

If IP lookup fails or the country has no configured language, a supported
browser language is used, with English as the final fallback. A manual language
selection always wins. Playback country remains independent and can still be
changed for availability filtering.

## Request and pipeline

`GET /api/response-languages` supplies language names and the country mapping.
`POST /api/questions` accepts an optional canonical `response_language`, for
example `da`. Unsupported values are rejected with HTTP 400. Older clients
that omit it retain their previous behaviour.

The preference flows through Jobs and graph state to answer generation; it is
never included in FunctionGemma input or catalogue audio/subtitle constraints.
Selected language is recorded alongside routing and included in the final UI
result. Titles, URLs, person names and citation IDs keep their original values.

Both direct replies and catalogue replies receive an explicit system-prompt
instruction. The fixed “All results” heading is localized as well. Deterministic
no-results text and any appended missing live listings are translated when a
non-English reply is selected, preserving facts and citations. These exceptional
paths require an additional LLM call. Normal catalogue generation uses the same
single answer-generation call as before.

Recorded demo answers retain their recorded language and the demo notice says
so. The language selector does not imply that an offline recording is generated
again or translated.

## Verification on 23 November 2026

- 72 Python tests passed across reply-language/API, chat pipeline, execution
  tracing, filter audit UI, benchmark and catalogue audit tests.
- 7 JavaScript tests passed: IP precedence, manual override/persistence, returning
  to Automatic, multilingual-country choice, failed lookup, unsupported country
  and failed settings.
- Real cluster LLM: English question → Danish reply; Danish question → English
  reply. A catalogue answer after the heading correction contained **Alle
  resultater** and preserved **Dream Scenario** and `[ARD:31]`.
- Visual check in the in-app browser used a **mocked DK IP-country response**:
  Automatic (Danish), manual German and persistence after reload were observed.
- The actual external lookup returned **HTTP 429 / Rate limit exceeded** during
  verification. The live IP-based suggestion could therefore not be verified
  against the real provider; its failure uses the browser/manual fallback.

Run from the repository root:

```sh
python -m pytest tests/test_response_language.py tests/test_chat_pipeline.py \
  tests/test_executions.py tests/test_filter_audit_ui.py \
  tests/test_benchmark.py tests/test_catalogue_audit.py -q
node --test tests/ui_reply_language.test.cjs
```

No new dependency, model download, database/index rebuild or Jenkins change is
required. Deployment uses the existing app build; reply-language support was deployed
to the shared cluster UI by Jenkins build 99. Layout updates use the same pipeline.
