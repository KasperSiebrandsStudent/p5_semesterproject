# Broadcaster metadata overview

This document shows representative metadata records from **3Cat** and
**ARD**, both before and after normalization.

The source mappings are defined in
[`config/psm_ondemand_mappings.yaml`](config/psm_ondemand_mappings.yaml). The examples are covered by
[`tests/test_psm_data.py`](tests/test_psm_data.py).

## EBUCorePlus in Qdrant

Catalogue payloads include an `ebucoreplus` JSON-LD object of type
`ec:EditorialObject` alongside the flat fields used by retrieval. The JSON-LD
context and profile version are in [`config/fields.yaml`](config/fields.yaml).
The mapping uses [EBUCorePlus 2.1.0](https://github.com/ebu/ebucoreplus/releases/tag/v2.1.0).

| Catalogue field | JSON-LD property or path |
| --- | --- |
| `id` | `ec:hasIdentifier` → `ec:identifierValue` |
| `title` | `ec:title` |
| `description` | `ec:contentDescription` |
| `duration` | `ec:hasDuration` → `ec:equivalentTime` in seconds |
| `genres` | `ec:hasGenre` → `skos:prefLabel` with the broadcaster's category label |
| `audio_languages` | `ec:isInstantiatedBy` → `ec:hasAudioTrack` → `ec:hasLanguage` |
| `subtitle_languages` | `ec:hasSubtitling` → `ec:hasLanguage` |
| `age_rating` | `ec:hasRating` → `ec:ratingValue` with the broadcaster's rating label |
| `programme_url` | `rdfs:seeAlso` links to the broadcaster's watch page |
| `available_from` | `ec:hasPublicationHistory` → `ec:hasPublicationEvent` → `time:hasBeginning` for a timestamp with a time zone |
| `available_until` | `ec:hasPublicationHistory` → `ec:hasPublicationEvent` → `time:hasEnd` for a timestamp with a time zone |
| `publication_region` | `ec:hasPublicationHistory` → `ec:hasPublicationEvent` → `ec:hasPublicationRegion` → `ec:name` |

Language concepts carry the normalized code in `skos:notation`. The catalogue
provides language lists, so track counts and track IDs are unknown. Missing
values are omitted from the JSON-LD. Live schedule records are handled by the
programme-guide cache.

### Geographic availability

The flat Qdrant payload also retains source-specific geographic signals: ZDF `source_geo` comes from the default media on an exactly matched public programme page; NONE, DE and DACH are interpreted as world, Germany and Germany/Austria/Switzerland, respectively. Unknown codes remain unknown. The public page can also supply ZDF season, episode and content-type values; if unavailable or unmatched they are left empty. 3Cat content type is its raw `tipus_contingut` code.

Other source signals are:
`source_geo` comes from 3Cat's media response (`media.geo` inside the media
API response), and `source_geoblocked` comes from the ARD player widget's
`geoblocked` field. These raw signals are retained alongside the shared
`publication_region`: 3Cat `TOTS` maps to `world`, `ESPANYA` to `ES`, and
ARD `geoblocked: true` maps to `DE` and `false` to `world` under the project's
interpretation of that flag. Missing fields and unrecognized codes leave the
region unknown.
The region is shown in results and supplied to the answer model. The chat asks
for the viewer's country and filters out programmes whose known region does not
match, as well as those whose known availability end has passed. Programmes
with unknown region or expiry stay in the results and are marked unverified.
Guide entries commonly lack region metadata. Playback can depend on other factors.

In live samples, 3Cat returned `TOTS` alongside `Geolocalització: món`
(world) and `ESPANYA` alongside `Geolocalització: Espanya` (Spain). Other
codes have not been validated. ARD's boolean may depend on the location of the
request; both ARD mappings are interpretations, not a country list supplied by
ARD. Playback may also depend on time, rights and other factors.
Existing records are not automatically refreshed by an incremental build;
they need a re-fetch to acquire these fields.

## 3Cat

### Raw record

```json
{
  "programId": "crid://crid.3cat.cat/id/asset/6004201-1-8205",
  "Title": [
    "T1xC1 - Operacio sortida",
    "Episodi 1"
  ],
  "Synopsis": "El Ricard i el Roger son...",
  "PublishedDuration": "PT28M12S",
  "category": "series",
  "media": {
    "informacio": {
      "descripcio": "El Ricard i el Roger son pare i fill.",
      "permalink": "https://www.3cat.cat/3cat/operacio-sortida/video/4213590/",
      "codi_etic": {
        "text": "Per a tots els publics",
        "id": "CE_TP"
      }
    },
    "idiomes": [
      {
        "id": "PU_CATALA",
        "desc": "Catala",
        "main": true
      }
    ],
    "subtitols": [
      {
        "text": "Catala (SPS)",
        "iso": "ca",
        "format": "ebuttd"
      }
    ]
  }
}
```

### Normalized record

```json
{
  "id": "crid://crid.3cat.cat/id/asset/6004201-1-8205",
  "title": "T1xC1 - Operacio sortida",
  "description": "El Ricard i el Roger son pare i fill.",
  "duration": 1692,
  "genres": ["series"],
  "audio_languages": ["ca"],
  "subtitle_languages": ["ca"],
  "age_rating": "CE_TP",
  "programme_url": "https://www.3cat.cat/3cat/operacio-sortida/video/4213590/",
  "available_until": "2099-01-01T00:00:00Z"
}
```

`PT28M12S` becomes `1692` seconds, and `PU_CATALA` becomes `ca`.

## ARD

### Raw record

```json
{
  "id": "Y3JpZDovL2FyZC5kZS9wbGFuQVJE",
  "title": "Dream Scenario",
  "synopsis": "Spielfilm 2023\n\nPaul <b>(Nicolas Cage)</b> &amp; Familie.",
  "maturityContentRating": "FSK12",
  "availableTo": "2026-12-13T04:30:00Z",
  "category": "Filme",
  "mediaCollection": {
    "embedded": {
      "meta": {
        "durationSeconds": 5639
      },
      "subtitles": [
        {
          "kind": "normal",
          "languageCode": "deu"
        }
      ],
      "streams": [
        {
          "media": [
            {
              "audios": [
                {
                  "kind": "standard",
                  "languageCode": "deu"
                },
                {
                  "kind": "standard",
                  "languageCode": "eng"
                }
              ]
            }
          ]
        }
      ]
    }
  }
}
```

### Normalized record

```json
{
  "id": "Y3JpZDovL2FyZC5kZS9wbGFuQVJE",
  "title": "Dream Scenario",
  "description": "Spielfilm 2023 Paul (Nicolas Cage) & Familie.",
  "duration": 5639,
  "genres": ["Filme"],
  "audio_languages": ["de", "en"],
  "subtitle_languages": ["de"],
  "age_rating": "FSK12",
  "available_until": "2026-12-13T04:30:00Z"
}
```

HTML is removed from descriptions during normalization, so `<b>` is removed
and `&amp;` becomes `&`.

## Related implementation

- [`config/psm.yaml`](config/psm.yaml): source URLs and channels
- [`config/psm_ondemand_mappings.yaml`](config/psm_ondemand_mappings.yaml): on-demand field and geographic mappings
- [`config/psm_live_mappings.yaml`](config/psm_live_mappings.yaml): live guide field mappings
- [`data/psm/normalize.py`](data/psm/normalize.py): normalization helpers
- [`data/psm/mapping.py`](data/psm/mapping.py): source-to-canonical mapping
- [`tests/test_psm_data.py`](tests/test_psm_data.py): offline examples and assertions
