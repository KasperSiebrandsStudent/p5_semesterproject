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

Original 3Cat source titles are preserved. Presentation titles separate episode
prefixes as described in the correction below. This UI remains VOD-only.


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


## Cluster rollout: 2026-11-12

Deployed code: `d1ce7e4fec0fee3bea2ea4b484640250043bd60b`, on Worker 2 at
`http://172.24.198.44:8765` (VPN). This includes the UI, language fixes,
translation control and retrieval timing breakdown.

- 233 automatic tests passed in PSM mode, excluding the separate legacy rating suite.
- Compatible hybrid candidate: 9,702 persisted vectors verified, all 9,702 reused
  from the checked embedding cache, 27/27 direct title/filter controls passed.
- Dataset: 2,643 3Cat + 7,059 ARD VOD records, source release
  `20261112T084333Z-aefc41f1155b`; source timestamps and the existing quarantine
  policy are preserved. No new harvest or shared pointer activation occurred.
- UI collection: `ebu_vod_20261112T084333Z_aefc41f1155b_fe877d04`.
- Focused browser acceptance: Danish/3Cat/hybrid-filter-only and English/ARD/BM25,
  each with five records, generated answer and optional card translation. Both
  source/audio/duration filters, exact citation IDs, translations' source IDs,
  restoration/caching and new timing fields passed. Answer languages were
  manually reviewed; this is not a broad relevance or translation quality study.
- The final Danish probe took 19.176 s in pipeline + 21.733 s translation;
  English took 26.377 s + 14.902 s translation. These sequential probes are not
  controlled performance comparisons.
- A further production question, “Find ARD programmes about Natur.”, exercised
  actual semantic hybrid retrieval: query embedding 0.811 s, BM25 0.001 s,
  Qdrant 0.012 s, catalogue preparation 7.953 s, pipeline 26.002 s and worker
  elapsed 34.108 s. Citation checks passed. Embedding/Qdrant are explicitly
  absent in filter-only/BM25 probes.
- Desktop and mobile layouts were inspected; English interface text, exact
  terminal step/timing names and machine-translation/original data views remain.

The temporary preview service was stopped after rollout. Acceptance and build
reports plus rollback configuration are under
`/home/daki/p5-catalogue-ui/rollouts/ui-prototype-*.json`.
The rollback file preserves the previous source, unit and status. The live
service uses a separate systemd override; old source/data remain available.
Shared Jenkins publishers were not changed. The UI remains a pinned snapshot.

Preview testing caught malformed JSON, exhausted translation completion budgets,
Danish/Swedish confusion and a copied long-ID error. Structured output with
bounded short references, supported low reasoning, explicit target language,
and guarded source-ID restoration address those failures. Model translations
can still have wording errors or retain a proper title; the UI marks them as
machine translations, flags retained original titles, and keeps originals.
The initial rollout retained 3Cat prefixes; the subsequent correction below separates them for display.

## 3Cat display-title correction

For 3Cat only, a leading episode prefix such as `T1xC12 - ` is separated from
an otherwise nonempty descriptive title at presentation time. The same clean
title is supplied to the answer model and translation jobs. Source records,
indexes and stable IDs remain unchanged. Original title and episode code are
available in card metadata. Citation checks recognize both title forms. A title
consisting only of an episode code is not guessed or replaced with a made-up name.

Card numbering uses `1. ` rather than `01` concatenated with the title. The timing
breakdown reserves only the necessary width for values; labels such as Query
embedding and Dense result checks stay on one line.

Validation: 244 automatic PSM tests passed; original/clean title aliases, source
immutability, provider scoping, separators and unknown/missing titles are covered.


The title/label correction was deployed on the same URL from code commit
`fcdd4fd2f602931eb5c00b480a934cf9e306b7fd`. The exact test question,
`Find the 3Cat programme titled "De pel·lícula".`, returned `1. De pel·lícula`
on the card and the clean title in the generated answer. Original metadata
retained `T1xC12 - De pel·lícula`, episode code `T1xC12` and the same stable UID.
Browser layout checks measured all eight timing labels at one line (16.5 px)
with `white-space: nowrap`. Existing compatible BM25/Qdrant artifacts were reused;
no source records or old manifests were edited. Rollback information is in
`/home/daki/p5-catalogue-ui/rollouts/title-fix-rollback.json`.
