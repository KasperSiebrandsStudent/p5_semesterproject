# AAU DAKI Prototype UI

Branch `ui-prototype` builds on `user-input-language`. The redesigned UI follows
the supplied sketch: question and generated answer above numbered programme
cards, search dashboard on the right, composer and translation switch below.
English interface text, existing EBU slate/cyan palette, local Poppins fonts and
logo are retained. Answer prose follows the original question's language.

## Optional translation

The default is original programme titles/descriptions. Turning on “Translate
titles and descriptions” requests machine translations of the returned cards
into the language of that question. The original question is sent unmodified.
Original titles, descriptions, IDs, source data, generated answer and citations
remain unchanged. Originals are available under each card's details. The answer
retains original titles, with numbered UI citation links to the matching cards.

Translation is a separate server job, serialized with search jobs, bounded by
the existing 240-second worker timeout. Only a completed search job may supply
translation records; arbitrary user-supplied records/paths are rejected. Results
are cached for that search during the server session, and toggling off restores
original text immediately. The switch may be set before submitting a question.
A new question gets its own translations; no chat memory is introduced.

The existing model translates in bounded JSON batches, with strict identity,
field, missing-value and size checks. These detect structural failures, not
semantic mistranslations. A failed translation leaves all source records intact
and displays originals. Machine translations are labelled and their timing is
separate from the unchanged terminal pipeline timing. Translation can add model
latency; no catalogue/index/embedding or daily publisher changes are needed.

Titles containing 3Cat episode prefixes are still original source titles;
normalizing those prefixes is separate work. This UI remains VOD-only.


## Explicit output language

Preview testing caught a Danish question answered in Swedish. This branch now
uses seeded local `langdetect==1.0.9` and passes an explicit target language to
both the answer and translation models. Audio/subtitle/provider fields are not
used for detection. A detector score is an estimate, not calibrated confidence;
very short/ambiguous input falls back to Danish and is labelled as a fallback
in the dashboard. Detection does not guarantee the generated language is correct.
See [langdetect documentation](https://github.com/Mimino666/langdetect).

GPT-OSS translation requests use `think=low` and bounded context/output. The
original `think=false` translation probe exhausted its output budget without a
final answer; only final answer content may be parsed as translations. No
reasoning text is used as programme data. See [Ollama thinking controls](https://docs.ollama.com/capabilities/thinking).

## Timing breakdown

The existing 14 trace steps and terminal formatter are unchanged. Beneath that
report, the UI shows measured query embedding, lexical BM25 search, Qdrant
requests, dense result validation and hybrid rank fusion. Query embedding includes
model-digest checks and HTTP time, not just GPU computation. Component times are
included in retrieval/stage time and must not be added to the pipeline total.
BM25 and hybrid filter-only requests show embedding/Qdrant as “Not used”.
Catalogue/index preparation, router setup and worker elapsed are shown separately;
worker elapsed includes preparation and the pipeline, ending before the result
file is written. Translation has its own separate elapsed time.

The hybrid implementation fingerprint changes with retrieval instrumentation.
Build a genuinely compatible new hybrid candidate from the same approved source
and verified embedding cache; never edit an old manifest to bypass the guard.

Translation now uses structured JSON with per-batch short-reference enums and
strict identity/missing-field validation. It has a separate bounded title pass;
episode prefixes are preserved outside the model. Some proper titles may still
be retained; the UI labels an unchanged original title explicitly. Machine
translation quality still needs review against the preserved original text.
