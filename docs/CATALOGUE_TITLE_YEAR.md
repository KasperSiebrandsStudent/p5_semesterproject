# Limited rollout: catalogue titles and unknown years

Branch `fix/catalogue-title-year`, based on main `005618f`.

This rollout contains the two changes authorized on 24 November:

- Do not append our `(?)` marker when the release year is unavailable. Preserve
  valid source years and question marks that are genuinely part of a title.
- Present a pure 3Cat episode code as a missing-title label with known season
  and episode numbers in Danish, English or German. Preserve real names after
  a code, including `01T1xC12 - De pel·lícula`. Conflicting episode metadata is
  not silently resolved. The API retains the pre-presentation `original_title`.

The graph passes the selected language to the context formatter. Programme
cards use the same title helper; their missing-title label follows later menu
language changes. Genuine programme names stay in their source language.
Historical saved answers and demo recordings are not rewritten.

The category-translation prototype is deliberately excluded: no category
configuration, changed category prompts, localized genre context or category
API fields are included. Retrieval, ranking, source records, model selection
and database configuration remain unchanged. No harvest or reindex is needed.

140 Python tests and 50 UI JavaScript tests pass. Coverage includes omitted,
known and malformed years, genuine title punctuation, pure/prefixed episode
codes, source scope, conflicting metadata, API source preservation, menu-language
changes and unchanged genre handling. Production verification follows Jenkins.

This presentation change does not verify free model prose or fix the separate
routing, relevance and source-faithfulness issues.
