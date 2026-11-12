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
