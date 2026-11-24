# Data extraction and catalogue building

This document describes how the project collects programme metadata from 3Cat, ARD and ZDF, stores on-demand programmes, and loads live schedules. It also explains how to extend the extraction and records the issues encountered so far.

## Overview

There are two separate data flows:

1. **On-demand catalogue:** fetch programme metadata, map it to shared fields, generate embeddings and store records in local Qdrant. The chat builds a BM25 index and uses the stored embeddings for semantic search.
2. **Live programme guide:** fetch channel schedules separately and cache them in `data/epg/`. Live guide records are not part of the on-demand Qdrant catalogue.

Source endpoints and channels are in [`config/psm.yaml`](config/psm.yaml); on-demand field and region mappings are in [`config/psm_ondemand_mappings.yaml`](config/psm_ondemand_mappings.yaml), and live mappings are in [`config/psm_live_mappings.yaml`](config/psm_live_mappings.yaml). Shared field definitions are in [`config/fields.yaml`](config/fields.yaml); [`config/sources.yaml`](config/sources.yaml) connects database sources to the search system.

```text
3Cat DVB-I catalogue + media API ─┐
                                 ├─> map and normalize ─> embeddings ─> Qdrant
ARD Mediathek catalogue ─────────┤
ZDF DVB-I on-demand catalogue ────┘                           │
                                                            └─> search indexes
3Cat, ARD and ZDF programme guides ─────> normalized schedule ──> guide cache
```

## On-demand extraction

The entry point is [`data/psm/build_database.py`](data/psm/build_database.py). It processes the sources configured under `sources` in `config/psm.yaml`. The source-specific fetchers are in [`data/psm/fetch.py`](data/psm/fetch.py).

### 3Cat

The fetcher reads the DVB-I categories, then each category's groups, and finally the programmes in each group. It matches `ProgramInformation` to `OnDemandProgram` by programme ID, flattens the XML into a record, and avoids processing the same ID twice. For new programmes it also requests the 3Cat media API, which can supply information such as the description, languages, age rating and public programme link. The category is included in the mapped genres.

A failed group-contents request is retried and, if still unavailable, recorded as skipped; extraction continues with the next group. Failures fetching the root category list or an individual category page are not covered by that group-level skip and can still stop the build. Media-detail failures are logged and may leave that programme with missing fields; they do not currently mark the entire catalogue as incomplete.

### ARD

The fetcher reads the Mediathek catalogue's root rubrics, their widgets, any paginated widget lists, and individual programme pages. It uses the `player_ondemand` widget from a programme page and avoids duplicate IDs. Programme-detail requests run concurrently. For URL-safe catalogue item IDs, the fetcher also constructs an ARD Mediathek `/video/<id>` page link; playback availability still depends on rights and location.

If an ARD catalogue, category, pagination or programme-detail request fails, the failure is logged and recorded as incomplete while extraction continues where possible. For some server errors on a detail page, the fetcher may use the broadcaster's teaser metadata instead. Such a record can lack fields available on the full detail page; a normal incremental build does not automatically refresh an already stored ID.

### ZDF

The fetcher reads categories and box sets for ZDF, ZDFinfo and zdf_neo from the DVB-I group endpoints advertised by the service list. It follows pagination and joins programme information to on-demand locations by CRID, deduplicating across groups and channels. Only explicitly available on-demand locations become catalogue records. For new records the importer requests programme details and follows the DVB application descriptor. When it explicitly lists an HTTPS ZDF website application, the application base and location form the public programme link; TV-app links are not substituted. The detail endpoint can provide audio, subtitles, age rating and availability metadata missing from a box-set page. Existing records are not re-enriched by a normal incremental build; a fresh rebuild is needed to retry optional website metadata. The importer also inspects the public ZDF page when available. It accepts website content type, season, episode and default-media geography only from a video whose identifier and URL both match the DVB-I record. Region values NONE, DE and DACH map to world, DE and DACH; unsupported codes remain unknown. NONE-to-world is the project interpretation of a no-geoblock signal, not a guarantee of playback. Website metadata is optional and changes in the page format may leave fields unknown. Failed groups and pagination are marked incomplete so existing catalogue records are retained.

### Requests and limits

`fetch.py` restricts requests to hosts declared in `config/psm.yaml`, uses a shared session and a 30-second request timeout, and retries connection failures, HTTP 429 and server errors. `fetch_workers` controls concurrent programme-detail requests; its current configured value is **12**. It does not make every stage of extraction parallel.

`limit` in `config/psm.yaml` is a total configured limit split across the configured sources; `limit_per_source` is used when `limit` is null. Both are currently null, so the configured build is unlimited. `--limit N` sets a per-source limit; `--unlimited` ignores configured limits. Limits apply to records encountered, so excluded or incomplete records can make the number stored smaller.

### Mapping and storage

[`data/psm/mapping.py`](data/psm/mapping.py) maps raw source fields using the paths in `config/psm_ondemand_mappings.yaml`. Every broadcaster uses the same field order in both mapping files. A `null` mapping means there is no direct source path; comments identify fields handled by an adapter or derived from other values. Dot-separated paths can traverse nested dictionaries and lists. [`data/psm/normalize.py`](data/psm/normalize.py) cleans text, converts durations to seconds and normalizes known language codes. Missing optional fields remain empty and are recorded in `metadata_missing`; they are not inferred. Each newly fetched record stores `observed_at`, `source_values` (the mapped source values before normalization) and `generated_text: false` to describe this pipeline. It does not retain the entire source response. `added_to_db` is set at first insertion and preserved on replacement; for legacy records without that timestamp it remains unknown.

Examples of source-specific handling:

- 3Cat uses the media API's `informacio.temporada.idName` season code and `informacio.capitol` episode number when supplied. Episode title codes such as `T2xC5` fill missing numbers.
- ZDF film pages can identify the same DVB-I programme through the main film's video ID and target URL. A matched film can supply default-media geography, labelled cast and director credits, and a website FSK label when the DVB-I minimum age is absent. A missing or unmatched page leaves those fields unknown.
- ARD promotional clips identified by their type or title are excluded during new catalogue extraction. Search also excludes promotional clips by default, including ones already stored; an explicit trailer/promo search can include them.
- Broadcaster age labels, such as `FSK12` and `CE_TP`, are kept as labels rather than converted to numerical ratings.

The available-from and available-until values form the known on-demand window; future start dates are excluded by the availability check. 3Cat and ZDF expose a start date in the DVB-I records checked, while ARD start dates remain unknown unless a reliable source is found. The ARD `broadcastedOn` and `broadcastedOnDateTime` fields are not used as availability start because they do not explicitly establish a playback window. ARD and 3Cat source samples did not expose structured cast or director fields, or explicit keyword lists. The source-provided ARD series title and 3Cat topic label are mapped as searchable keywords when present; they are source-backed labels, not editorial keyword lists. ZDF page SEO keywords are mapped if present. These missing values are not invented.

New programmes are converted to text using the search-field settings in `config/index_method_settings.yaml`, then embedded with the BGE-M3 model via Ollama. The normalized record and vector are written to the Qdrant collection configured in `config/psm.yaml`. [`data/psm/ebucoreplus.py`](data/psm/ebucoreplus.py) also adds an EBUCorePlus JSON-LD representation to each catalogue payload.

A normal build reuses existing records and vectors for known broadcaster IDs and fetches/embeds new ones. For a complete, unlimited fetch it deletes stored catalogue records that were not seen. A limited fetch does not perform that catalogue deletion. Consequently, changes to an existing source record or mapping are not normally re-fetched on an incremental build.

After a successful update, the build exports per-source dense vectors to `data/indexes/dense/` and removes the existing BM25 cache. BM25 is rebuilt from the database when the chat starts. The chat must reload/restart to use the updated catalogue and indexes. Searchable text changes require a fresh rebuild and re-embedding of all affected sources; an incremental update leaves existing vectors unchanged.

## Running a build

From the project root, with the project dependencies installed and the configured Ollama embedding service reachable:

```sh
python -m data.psm.build_database                # configured limits
python -m data.psm.build_database --limit 100    # at most 100 encountered per source
python -m data.psm.build_database --unlimited    # ignore configured limits
python -m data.psm.build_database --fresh        # re-fetch and rebuild at configured limits
```

A complete `--fresh` build fetches and embeds the records before replacing the existing collection. It can be expensive: it re-fetches and re-embeds the catalogue. It is useful after mapping or normalization changes that need to apply to already stored records. The replacement of the selected records is not an atomic database swap; a failure during the subsequent replacement or index-writing phase can still require recovery.

### Jenkins

In [`Jenkinsfile`](Jenkinsfile), a Jenkins timer runs the database stage every six hours (`H H/6 * * *`, using the Jenkins controller time zone). Code changes are checked separately every five minutes. To run it on demand, select **DATABASE** and choose **DATABASE_SOURCE** (`all`, `3cat`, `ard`, or `zdf`) under Build with Parameters. Select **RESET_DATABASE** as well to pass `--fresh`; only the selected source is replaced. The stage uses Docker volumes `ebu-chat-qdrant` and `ebu-chat-indexes`, then restarts the chat container after a successful command. The embedding endpoint must be available; model loading is handled by the separate model stage/settings.

Check the build log for `WARNING: Incomplete catalogue` and individual skipped group/page messages. A build can finish successfully with warnings and an incomplete catalogue; success alone does not prove every source was fully extracted. A later build retries source enumeration and skipped groups. If an ARD detail failure caused a teaser-only record to be stored, an incremental run treats that ID as known and may not retrieve the full detail; refreshing it requires additional handling or a suitable fresh rebuild.

### Incomplete builds and preservation

If a tracked 3Cat group or ARD page/item fails, the build reports the skipped identifiers and does not delete unseen existing **catalogue** records. It still adds newly found records. When `--fresh` is requested but the fetch is incomplete, it retains the existing catalogue and adds only IDs not already stored, instead of replacing or duplicating existing records. Old live records left by older database versions are still removed separately.

This protection applies to failures that are actually tracked as skipped. It does not guarantee that every possible parsing error, missing metadata field, or partial media-detail response is detected as an incomplete catalogue. A fatal error outside the handled paths can still stop the job.

## Live programme guides

[`data/psm/live.py`](data/psm/live.py) fetches schedules independently of the database build:

- **ZDF:** the DVB-I schedule supplies ZDF, ZDFinfo and zdf_neo. Schedule entries are kept separate from the on-demand catalogue; DVB-I subtitle languages and minimum ages are retained when present.
- **3Cat:** the DVB-I schedule is requested per configured channel. Channel 33 uses the live page for now/next because it has no configured DVB-I service; where provided, it maps synopsis, episode number, rating, end time and the Catalan-subtitle indicator.
- **ARD:** the programme API is requested per day for the configured channels. Its `UT` feature marks subtitles as available without implying a language; absent `UT` is not treated as proof that subtitles are unavailable.

The live mappings list 3Cat, ZDF and ARD explicitly; 3Cat and ZDF share the DVB-I field mapping. Date and programme joins are handled by the adapters. Live schedule rights are not inferred from a separate on-demand copy.

The guide fetch runs channel/day requests in parallel, logs failed parts, merges available results and removes duplicate channel/start/title entries. The guide is cached in `data/epg/`; refresh interval, retry interval, days and time zone are configured in `config/psm.yaml`. The `Guide` retains a previous cached guide when a fetch fails or returns no records, but a partially successful fetch can contain fewer channels or days than expected. A schedule is not proof of on-demand availability.

A live-specific query searches the guide. A combined **“live or on demand”** request searches the catalogue and programmes on air now; an ordinary catalogue request does not automatically include the guide. Live topic matching depends on guide metadata and currently has limited language-specific expansion; it can miss relevant programmes.

## Adding metadata fields

1. Inspect real source responses and identify which raw path contains the field, its type and whether it is optional or a list. Do not infer a value when it is missing.
2. Add the canonical field and its meaning to `fields` in `config/fields.yaml`. `mapping.check()` rejects mapped fields that are not declared there.
3. Add the source-specific mapping under `sources.<source>` in `config/psm_ondemand_mappings.yaml`. For example, a nested field might be mapped as `new_field: media.details.newField` if that is the actual response path.
4. If needed, add a normalizer and missing-value handling in `data/psm/mapping.py` / `data/psm/normalize.py`. Add EBUCorePlus conversion in `data/psm/ebucoreplus.py` if the field should be represented there.
5. If the field must affect retrieval, add the appropriate search policy in `config/index_method_settings.yaml`. A user-facing filter or router argument may additionally need changes to `models/movie_query_template.xml`, the tool schema and the matching rules. A mapping alone does not make a field searchable or available as a filter.
6. Add representative offline tests in `tests/test_psm_data.py` and retrieval/router tests as applicable, including missing and malformed values. Review `metadata_overview.md`.
7. Plan a rebuild for existing records. A normal update skips already known IDs; mapping and embedding changes do not automatically refresh them. A fresh build re-fetches and re-embeds and should be scheduled with the preservation limitations above in mind.

## Adding another broadcaster

Adding a broadcaster needs a fetcher and tests as well as configuration; adding a URL alone is not enough.

1. Examine the broadcaster's catalogue format, IDs, pagination, detail endpoints and permitted access. Configure its source, URLs, aliases and field paths in `config/psm.yaml`. The configured URL hosts must cover any endpoints the fetcher calls because the HTTP helper checks hosts.
2. Implement a source-specific iterator in `data/psm/fetch.py` and register it in `FETCHERS`. It should yield `(broadcaster_id, raw_record)` pairs, respect known IDs and limits, and report skipped requests through the incomplete-fetch mechanism. Handle pagination and duplicate IDs deliberately.
3. Map and normalize the new source into the shared fields, keeping IDs stable and missing data explicit. Register a search-facing source with its `psm` key in `config/sources.yaml`. Add source names and aliases to the UI/router where required.
4. If live TV is supported, configure channels and implement or extend the guide adapter in `data/psm/live.py`; catalogue extraction alone does not add a live guide.
5. Add mocked-response tests for pagination, duplicate IDs, normal records, missing metadata, failures and incremental builds. Check that incomplete fetches cannot delete existing records and that dense vectors remain aligned with catalogue records.
6. Run a small, controlled build first, inspect normalized records and search results, then schedule a full build. Verify the log for skipped content and check the generated indexes before restarting the chat.

## Issues found so far

### 3Cat group 56036: repeated HTTP 504

On 19 November 2026, Jenkins repeatedly timed out fetching `crid://dvb.org/metadata/collections/boxsets/56036`, the **Fora de carta** group. Independent requests reproduced HTTP 504 after roughly 21 seconds. The category endpoint and a different group's contents returned HTTP 200; a nonexistent group also returned an empty HTTP 200 response. Removing `sid` or `type`, or trying a `pageSize` parameter, did not fix the failing group; a `limit` variant timed out in the test.

These observations point to a group-specific upstream failure, but do not establish its root cause or prove the group is empty. The fetcher retries, then skips that group and logs it so the rest of the build can continue. Until the endpoint works, a new catalogue may lack its programmes; existing catalogue records are retained on a tracked partial build.

### Date-only 3Cat episode titles

Some downloaded records use a broadcast date as their title. For example, `06/03/1984` has an Àngel Casas Show episode URL, but the title field itself contains only the date. During search result preparation, date-only 3Cat titles can be labelled using a programme name recovered from a matching URL slug, explicitly marked **“name from link”**. If the link supplies no usable name, the display says the programme name is unavailable. This is a display/search-output aid; it does not rewrite historical catalogue payloads or guarantee the inferred name's spelling.

### ARD trailers in short-programme results

Older stored ARD records included short trailers, which dominated a request for programmes under 30 minutes. New imports recognize promotional clips, and the search path excludes them by default even if they are already stored. Explicit trailer searches remain possible. Detection relies on the available type/title metadata and may not catch every promotional clip.

### Search and guide relevance

The broadcaster metadata is largely Catalan and German. A search using only English terms can miss live guide matches, and semantic catalogue search can still return weakly related candidates. A limited set of nature/wildlife terms is expanded for guide matching; this is not a general multilingual translation system or a relevance guarantee. The pipeline inspector should be used to distinguish candidates from final cited results.

### Broadcaster requests

A trusted integration can request an update using Jenkins' authenticated `buildWithParameters` endpoint, with `DATABASE=true` and `DATABASE_SOURCE=3cat`, `ard`, or `zdf`. For example, using an API token stored in a protected credential store:

```sh
curl --fail --user "$JENKINS_USER:$JENKINS_API_TOKEN" --request POST \
  --data-urlencode 'DATABASE=true' --data-urlencode 'DATABASE_SOURCE=3cat' \
  --data-urlencode 'CODE_TEST=false' --data-urlencode 'HOST_UI=false' \
  --data-urlencode 'RUN_TEST=false' \
  "$JENKINS_URL/job/general-pipeline/buildWithParameters"
```

An administrator must configure Jenkins access and credentials; the repository does not provision a public broadcaster endpoint. Jenkins job permissions alone do not restrict a caller to one parameter value. Do not give broadcasters this job credential if they must only trigger their own source: put an authenticated gateway in front of Jenkins that maps each broadcaster's identity to a fixed source, or configure separately permissioned jobs. The request queues an incremental update, so existing IDs' changed metadata still requires a fresh rebuild. A successful HTTP response means the build was queued, not that extraction completed.
