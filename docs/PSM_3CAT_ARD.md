# 3Cat og ARD i pipeline og MinIO

## Valgt datagrundlag

Integrationen læser kun det normaliserede VOD-katalog og dets aktive skema:

- Katalog: `/Users/gravgaard/Documents/p5/dvbi/person-a/katalog_normaliseret.jsonl`
- Skema: `/Users/gravgaard/Documents/p5/dvbi/person-a/interface/light_index_schema_v1.json`
- 7.255 poster: 3Cat 2.644 og ARD 4.611; ingen gentagne ID'er.
- Katalog SHA-256: `39e5f7b0a2a3069e328255a249aad6dee7f16e3dc266527fbfc5ce3c5f003662`.

Filerne kopieres uændret. Ingen tidligere høst-/pipelineforsøg genkøres. Det valgte
udsnit indeholder anbefalingsegnede VOD-poster; karantæne og lineær historik indlæses ikke.

## Forbered et snapshot

Installér `requirements.txt` og kør fra repoet:

```sh
python -m data.prepare_psm \
  --source /Users/gravgaard/Documents/p5/dvbi/person-a/katalog_normaliseret.jsonl \
  --schema /Users/gravgaard/Documents/p5/dvbi/person-a/interface/light_index_schema_v1.json
```

Output i `data/psm/`: `catalogue.jsonl`, `schema.json` og `manifest.json`.
Alle poster kontrolleres mod det medfølgende JSON Schema. Originale ID'er, null,
lister, råmetadata og kildebeviser bevares. Snapshot og indekscache er ignoreret i Git.

## Kør lokalt

```sh
CATALOG_FORMAT=psm-jsonl DATA_BACKEND=local python orchestrator.py
```

Der bruges separate indeks for `3cat` og `ard`. Indeksér kun title, description og
categories. Kildedata/raw, URL'er, proveniens og diagnostik indgår ikke i søgeteksten.
Modelkonteksten er en eksplicit liste af tilladte felter og indeholder ikke raw eller stream-URL'er.

Strukturerede filtre:

| Værktøjsargument | Datagrundlag |
|---|---|
| `source` | Præcist `3cat` eller `ard` |
| `max_duration_minutes` | `duration_s`, sammenlignet i sekunder |
| `audio_language` | Eksakt sprogkode i hele `audio_languages` |
| `subtitle_language` | Eksakt sprogkode i `subtitle_languages` |
| `category` | Eksakt kildekategori; ingen automatisk genreklassifikation |
| `max_age_rating` | Kendt `age_min`; ukendt er ikke nul |

Ukendte værdier opfylder ikke hårde filtre. En tom tekstforespørgsel tillader
filtrering alene. Filmratings, cast og director bruges ikke som programfiltre.
PSM-tilstand kræver i dette trin `DECISION_MODEL=functiongemma`; Jev's eksisterende
route-only-adapter udtrækker ikke de nødvendige strukturerede filtre.

Routerprompten beder om tyske og catalanske emneord ved danske/engelske forespørgsler.
Det er en modelinstruktion, ikke en dokumenteret løsning på tværsproglig retrieval.
Dette trin tilføjer ikke embeddings. Eksakte titler og deterministiske filtre kan
kontrolleres uden LLM; tværsproglig relevans skal måles separat.

## MinIO og Jenkins

Brug `CATALOG_FORMAT=psm-jsonl` og `MINIO_DATASET=psm-3cat-ard-v1`.

Første upload kan ske på én af disse måder:

1. Med MinIO-nøgler i miljøet: `python -m data.minio_store upload-data --directory data/psm`.
2. Jenkins `UPLOAD_DATA`: placér snapshotfilerne på agenten, og sæt `CATALOG_DIR`
   til den mappe **på agenten**. En sti på Peters Mac er ikke en sti på agenten.
3. I MinIO-konsollen: upload snapshotmappens tre filer til
   `ebu/datasets/psm-3cat-ard-v1/`. Upload katalog og skema først, manifest sidst.

Data skal ikke pushes til GitHub for at komme i MinIO.

Kør derefter Jenkins-jobbet med Script Path `Jenkinsfile.minio` og disse parametre:

```text
ACTION=BENCHMARK
CATALOG_FORMAT=psm-jsonl
MINIO_ENDPOINT=http://172.24.198.42:9000
MINIO_BUCKET=ebu
MINIO_DATASET=psm-3cat-ard-v1
```

Jenkins bruger credentialen `ebu-minio`. `CATALOG_DIR` bruges ved upload, mens
benchmark henter snapshotversionen fra MinIO. Kontrolsummer og format kontrolleres
før indlæsning; der faldes ikke tilbage til Kaggle, hvis et MinIO-snapshot mangler.
Ændrede data publiceres under en ny datasætversion. Benchmarkoutput indeholder
datahashes og kopi af snapshotmanifest, så input kan identificeres efterfølgende.

## Begrænsninger i det valgte snapshot

- ARD's `programme_url` er ukendt i alle 4.611 poster. Links konstrueres ikke fra ID'er.
- Fem 3Cat-poster mangler også programside.
- Tilgængelighedsstatus er beregnet ved `2026-10-29T11:57:58.607902Z`. ARD er
  `unknown`; 3Cats `available` er ikke en aktuel afspilningskontrol.
- `genre` er tomt; kildekategorier må ikke præsenteres som verificerede genrer.
- Modellen instrueres i at angive historisk status og ukendte links. Automatisk
  ID-kontrol beviser ikke, at alle sætninger i et genereret svar er korrekte.

## Tests

```sh
python -m unittest discover -s tests
PYTHONPATH=. python tests/test_rating_filter.py
```

Det nye PSM-testset kontrollerer IDs, ukendte værdier, kildeadskillelse,
varighedsgrænser, sprogfiltre, alder nul kontra ukendt, filtrering uden tekst,
modelkontekst, kildecitationer, routerens strukturerede filtre og MinIO-rundtur.
Kørsler med den rigtige model og autentificeret adgang fra Jenkins er separate live-tests.


## GitHub sync: 10 November 2026

The integration branch incorporates `decisionmodel@8de7764` (BM25 + BGE-M3 + RRF),
while retaining MinIO snapshots, the normalized PSM schema and separate provider indexes.
BM25 remains the default here. Set `RETRIEVAL_DENSE=true` or pass `dense=True` to
`BM25Search` to opt into hybrid retrieval after `bge-m3` is available on the configured
Ollama endpoint. `EMBEDDING_MODEL` selects the embedding model name.

PSM dense text uses the explicit title/description/categories configuration; raw
metadata and streams are excluded. Both branches apply the same structured filters.
The dense cache checks document identity, order, text, field configuration and model
name, instead of accepting any cache with the same row count. Model digests and actual
embedding request batching remain requirements before scheduling full dense builds.

The merge was verified with 40 offline tests and a local build/reload/search check
on the 7,255-record baseline. No live Ollama or collection calls were made.
The GitHub update has not yet been deployed to the separate Forgejo repository.

See [the daily data and index plan](DAILY_DATA_AND_INDEX_PLAN.md) for the proposed
manual cluster index build, source adapters, release publication and daily Jenkins job.
