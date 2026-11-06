# MinIO og Jenkins: første integration

**Aktuel standard:** Jenkins-jobbet bruger nu `psm-jsonl` og datasættet
`psm-3cat-ard-v1`. Følg [3Cat/ARD-vejledningen](PSM_3CAT_ARD.md) til de rigtige
PSM-data. XML-eksemplerne nedenfor beskriver den bevarede Kaggle-variant;
vælg `CATALOG_FORMAT=movies-xml`, `CATALOG_DIR=data` og `MINIO_DATASET=kaggle-v1`
for at bruge dem.

Integrationen bruger de eksisterende Kaggle-baserede `psm1.xml` og `psm2.xml`.
De repræsenterer to simulerede PSM-kilder. Senere kan indholdet erstattes med
normaliserede broadcaster-data. Dette er endnu ikke en integration til live PSM-API'er.

## Forbindelse

| Indstilling | Værdi |
|---|---|
| Konsol | `http://172.24.198.42:9001` |
| S3-endpoint | `http://172.24.198.42:9000` |
| Bucket | `ebu` |
| Jenkins credential-ID | `ebu-minio` |
| Første datasætversion | `kaggle-v1` |

Credentialen er af typen **Username with password**, hvor Username er MinIO Access
Key og Password er MinIO Secret Key. Jobbet skal kunne liste bucketens objekter
og læse/skrive under `datasets/` og `runs/`. Bucketen skal allerede eksistere.
Jobbet opretter hverken bucket, nøgler eller adgangspolitikker.

## Opret integrationsjobbet

1. Opret et **Pipeline**-job, eksempelvis `ebu-minio-integration`.
2. Vælg **Pipeline script from SCM**, Git og projektets eksisterende repo-adgang.
3. Vælg branchen `*/codex/minio-integration`.
4. Angiv **Script Path: `Jenkinsfile.minio`**. Bemærk store/små bogstaver.
5. Gem og kør **Build Now**. Første kørsel bruger `CHECK`.

Agenten skal have Python 3.10+ med `venv`, internetadgang til Python-pakker,
adgang til MinIO og til Ollama for benchmarks. Jenkins skal have Credentials
Binding-pluginet. Det eksisterende `JenkinsFile` bruges fortsat til at starte,
stoppe og kontrollere Ollama; MinIO-jobbet kører selve benchmarkprocessen.

Branchen og filerne skal være committed og pushed, før Jenkins kan hente dem.
At credentialen er oprettet er ikke i sig selv en test af adgang fra agenten.

## Kør i denne rækkefølge

### 1. CHECK

Brug standardparametrene. Forventet loglinje:

```text
Authenticated access OK: http://172.24.198.42:9000/ebu
```

Denne handling er læsende. Den tester autentificeret listing af projektbucketen,
ikke skriverettigheder eller Ollama. En HTTP 200 fra healthchecket er ikke nok.

### 2. UPLOAD_DATA

Kør med `ACTION=UPLOAD_DATA` og `MINIO_DATASET=kaggle-v1`. Jobbet publicerer de to
XML-filer fra checkoutet med SHA-256-kontrolsummer og et afsluttende manifest:

```text
ebu/
  datasets/kaggle-v1/
    psm1.xml
    psm2.xml
    manifest.json
```

Et allerede publiceret datasæt afvises. Ved ændrede data vælges en ny version,
eksempelvis `kaggle-v2`. Brug dette ene job som publiceringssted; der er ikke
implementeret en lås på tværs af forskellige publiceringsjob.

### 3. BENCHMARK

Start Ollama gennem det eksisterende job og kør derefter `ACTION=BENCHMARK` med
den publicerede datasætversion. Bekræft `OLLAMA_HOST` for den server, hvor
modellerne faktisk kører. Routeren er FunctionGemma, og den store model er som
standard `gpt-oss:20b`. Manglende modeller kan blive downloadet af den eksisterende kode.

Benchmarkjobbet:

1. Henter manifest og XML-filer og verificerer kontrolsummerne.
2. Bygger eller genbruger lokale BM25-indeks for netop disse data og konfiguration.
3. Kører det eksisterende benchmark med begge routermodeller.
4. Gemmer hver forespørgsels trace og benchmarkoversigten under `artifacts/run/`.
5. Uploader JSON-filer til et entydigt `runs/<run-id>/` og arkiverer dem i Jenkins.

En fejlet benchmarkkørsel uploader eventuelle delresultater med status `failed`.
Hvis fejlen opstår før der er resultater, er der kun Jenkins' byggelog.
Der uploades ikke hele workspace, `.env`, nøgler eller lokal indekscache.
Undlad at bruge personlige brugerforespørgsler som benchmarkinput, da traces indeholder forespørgsler og svar.

Indeksene er lokale pickle-filer fra egen kode. De hentes ikke fra MinIO. Fingerprintet
ændres ved nye XML-data, søgefelter, metadatamapping, relevant kode eller Python-version.

## Lokal udvikling

Installér med `python -m pip install -r requirements.txt` og opret eventuelt en
lokal `.env` efter `.env.example`. `DATA_BACKEND=local` er standard og bruger XML
fra `data/`. Opstart downloader ikke længere de ubrugte Kaggle-CSV'er; hjælperen
`data.downloader` er stadig tilgængelig separat til dataforberedelse og kræver
`pandas` og `kagglehub`, hvis den bruges.

Ved lokal MinIO-kørsel sættes `DATA_BACKEND=minio`, `MINIO_DATASET` og adgangsnøgler
i miljøet eller den ignorerede `.env`. Jenkins injicerer nøglerne via credentialen.

```sh
python -m data.minio_store check
python -m data.minio_store download-data
python orchestrator.py
```

Offline tests uden VPN, MinIO-adgang eller kald til modeller:

```sh
python -m unittest discover -s tests -p 'test_minio_integration.py'
PYTHONPATH=. python tests/test_rating_filter.py
```

## Afgrænsning

Dette trin flytter kataloginput og forsøgsoutput til objektlageret. Det indfører
ikke semantisk søgning, en delt SQL-database eller en vedvarende søgeservice.
Det eksisterende benchmark måler primært routing og køretid. Relevansfacit og
nDCG/precision-evaluering fra den overordnede projektplan er senere arbejde.

## Referencer

- [MinIO Python SDK 7.2.20 API](https://github.com/minio/minio-py/blob/7.2.20/docs/API.md)
- [Jenkins: brug af credentials](https://www.jenkins.io/doc/book/using/using-credentials/)
- [Jenkins: Credentials Binding](https://www.jenkins.io/doc/pipeline/steps/credentials-binding/)
