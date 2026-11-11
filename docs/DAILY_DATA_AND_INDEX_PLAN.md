# Plan: daglige 3Cat/ARD-data og versionerede søgeindeks

> Statusopdatering 11. november 2026: VOD-recovery og indeks-publicering er gennemført; se [driftsstatus](DAILY_REFRESH_OPERATIONS.md). Udvidelsen med live er beskrevet i [livestream-planen](LIVE_STREAMS_IMPLEMENTATION_PLAN.md). De daterede udgangspunkter nedenfor er historiske.

Dato: 10. november 2026. Status: implementeringsplan; den daglige høst er ikke aktiveret.

## Målet

Et separat Jenkins-job skal én gang dagligt forsøge at hente opdaterede metadata fra 3Cat og ARD, normalisere dem, bygge søgeindeks og publicere en kontrolleret version i MinIO. Søgepipelinen bruger seneste godkendte version og kan fortsat køres på en bestemt historisk version.

“Nye data” betyder her nye observationer fra broadcaster-kilderne, ikke blot en daglig genhentning af det samme MinIO-snapshot. Gamle observationer får aldrig et nyt `retrieved_at`, medmindre kilden faktisk er hentet igen.

## 1. Udgangspunkt og GitHub-opdatering

| Del | Verificeret udgangspunkt |
| --- | --- |
| GitHub | Seneste hentning viser ny kode på `decisionmodel`: `8de7764` fra 10. november, med BGE-M3 og BM25/hybrid søgning. `main` har ingen nyere ændringer i forhold til vores udgangspunkt. |
| Vores kode | De nye `decisionmodel`-ændringer er sammenflettet lokalt i `codex/minio-integration`, med bevaret MinIO- og PSM-understøttelse. 40 offline tests består. Ingen merge til gruppens branches. |
| Forgejo | Eksisterende deploymentsnapshot `519f001a02ac77f092982493c6c739d050c357f9`. Det er et særskilt repository, ikke et automatisk GitHub-spejl. Ny GitHub-kode skal overføres kontrolleret før næste clusterkørsel. |
| Jenkins | `ebu-minio-integration`, build 2: checkout og autentificeret MinIO-adgang bestået. Dette dokumenterer ikke endnu et clusterbygget indeks. |
| Data | `ebu/datasets/psm-3cat-ard-v1/` med 7.255 VOD-poster: 2.644 3Cat og 4.611 ARD. Dette er en historisk baseline, ikke et fast krav til fremtidige antal. |
| BM25 | Koden kan hente et fast MinIO-snapshot, validere kontrolsummer og bygge et separat lokalt indeks for hver kilde. |
| Dense | Ny BGE-M3-kode fra gruppen. I integrationsbranchen aktiveres den eksplicit med `RETRIEVAL_DENSE=true`; BM25 kan bygges uden modelkald. |
| Daglig høst | Endnu ikke koblet ind i semesterprojektets pipeline. |

Supplerende lokal kontrol af den sammenflettede kode: alle 7.255 poster blev indlæst og skemavalideret, begge BM25-indeks bygget, kendte titler fra begge kilder fundet og indeksene genindlæst uden genbygning. Denne kontrol brugte den lokale kopi af MinIO-snapshot’et og ingen netværks- eller modelkald. Den erstatter derfor ikke første `BUILD_INDEX`-kørsel på clusteret.

**To forskellige slags opdatering:** GitHub-kode opdateres ved en bevidst, testet integration. Jenkins’ daglige job henter nye metadata; det skal ikke automatisk merge uprøvet kode fra de andres branches.

Den oprindelige `PLAN_MINIO_DAKI.md` er et tidligt oplæg. Dette dokument er den konkrete fortsættelse med 3Cat, ARD, Jenkins og den eksisterende bucket.

## 2. Første leverance: bevis data → indeks på clusteret

Før vi tilføjer daglig netværkshøst, laves en manuel `BUILD_INDEX`-kørsel på det eksisterende snapshot:

1. Hent katalog, schema og manifest fra `psm-3cat-ard-v1` gennem `MinioStore`.
2. Kontrollér størrelser, SHA-256, JSON Schema, entydige ID’er, VOD-scope og begge kilder.
3. Byg BM25-indeks separat for `3cat` og `ard`, med `RETRIEVAL_DENSE=false`.
4. Kør søgekontrol uden en sprogmodel: en kendt titel fra hver kilde og filtre for kilde, varighed og lydsprog. Brug udvalgte gyldige poster fra det aktuelle datasæt; fremtidige kørsler må ikke kræve, at en bestemt historisk titel stadig findes.
5. Gem indeksmanifest med dataset-ID, dokumentantal, kodeversion, feltkonfiguration og kontrolsummer.
6. Hent de publicerede artefakter til et rent arbejdsområde, indlæs dem og gentag søgekontrollen. Et vellykket upload er ikke i sig selv bevis for, at indekset kan bruges bagefter.

**Færdigkriterium:** Jenkins kan bygge og genindlæse begge indeks fra MinIO-data uden Kaggle-fallback og uden at starte/generere med Ollama.

Der tilføjes en selvstændig CLI, foreslået `python -m retrieval.build_index`. Kommandoen findes ikke endnu. Den skal give maskinlæsbar status og fejle ved ugyldigt input.

## 3. Daglig kørsel

Foreslået job: **`ebu-daily-refresh`**, med egen `Jenkinsfile.refresh`, workspace og artefakter.

```mermaid
flowchart TD
    A[Daglig Jenkins-trigger] --> B[Hent 3Cat og ARD til nyt arbejdsområde]
    B --> C[Gem råsvar og hentelog]
    C --> D[Normalisér og validér]
    D --> E[Byg separate BM25-indeks]
    E --> F[Søgekontrol og genindlæsning]
    F --> G[Publicér versionerede data og indeks i MinIO]
    G --> H[Opdatér én current-peger som sidste trin]
    H --> I[Nye kørsler vælger den godkendte version]
    B --> J[Ved fejl: gem fejllog og behold current]
    D --> J
    E --> J
    F --> J
    G --> J
```

Startforslag til Jenkins-skema:

```groovy
triggers {
    cron('TZ=Europe/Copenhagen\nH 3 * * *')
}
options {
    disableConcurrentBuilds()
    timeout(time: 3, unit: 'HOURS')
}
```

Dette giver ét planlagt starttidspunkt mellem 03:00 og 03:59 dansk tid. Jenkins vælger et stabilt minut ud fra jobnavnet. Tidspunktet er et forslag; første fulde høst måles, før timeout og driftsvindue fastlægges. Flere tusinde detaljekald med de eksisterende pauser kan tage væsentligt længere end selve indeksbygningen. [Jenkins cron og tidszone](https://github.com/jenkinsci/jenkins/blob/master/core/src/main/resources/hudson/triggers/TimerTrigger/help-spec.jelly), [Pipeline options](https://www.jenkins.io/doc/book/pipeline/syntax/).

Jobbet får en fast refresh-indgang. En tidsplan på det nuværende job med standardhandlingen `CHECK` ville kun teste adgang hver dag, ikke hente nye metadata.

Planlagte og manuelle opdateringer går gennem samme publiceringsjob. `disableConcurrentBuilds()` beskytter kun det enkelte job; vi må ikke have et andet job, som samtidigt skriver til samme current-peger.

## 4. Indsamling og normalisering

Vi tager kun de relevante indsamler- og normaliseringsdele fra `dvbi` som reference. Ingen forsøg, backupmapper eller hele gamle pipelines kopieres med.

| Kilde | Relevant eksisterende kode | Skal tilpasses |
| --- | --- | --- |
| 3Cat | `scripts/hoest_3cat_katalog.py` og `scripts/berig_3cat_metadata.py` | Fjern faste oktoberstier; konfigurer seed/input, outputmappe og berigelsesinput pr. kørsel. Bevar CRID-/ID-kontrol og konflikthåndtering. |
| ARD | `scripts/hoest_ard_katalog.py`, `scripts/normaliser_ard_katalog.py` og relevante hjælpefunktioner fra `ARD_host.py` | Saml de nødvendige funktioner i en adapter, uden afhængighed af den lokale mappestruktur. Bevar kildebaserede links og pagineringskontroller. |
| Fælles kontrakt | `person-a/byg_katalog_v0.py`, `person-a/normaliser.py`, `person-a/catalogue_utils.py` og `interface/light_index_schema_v1.json` | Gør input/output til parametre, undgå skrivning ved import, og brug kørsels-ID og et fælles UTC-vurderingstidspunkt. |
| Snapshot | `data/prepare_psm.py` og `data/minio_store.py` | Parameteriser datasetnavnet i `prepare_psm`, som i dag skriver `psm-3cat-ard-v1` i manifestet. Bevar det eksisterende manifestformat for katalog og schema. |

Nye adaptere placeres under eksempelvis `data/collectors/threecat.py` og `data/collectors/ard.py`; navnene er forslag. Der hentes kun metadata, ikke videofiler eller undertekstfiler.

Hver observation skal have faktisk hentetid, kilde-URL, HTTP-status og body-kontrolsum. Dokumentér hvilke kategorier/lister/sider, der er traverseret. Den eksisterende ARD-høst dækker udvalgte rubrikker og direkte lister og dokumenterer selv, at fuld broadcasterdækning ikke er bekræftet. Det må ikke omtales som hele ARD-kataloget. 3Cat-rapporten skal ligeledes bevare eventuelle begrænsninger i pagineringen.

De eksisterende pauser og stopregler bevares som udgangspunkt. Ved 429 eller afvisning stoppes den pågældende høst og `Retry-After` registreres; vi genstarter ikke automatisk hele høsten med `retry(3)`. Netværksfejl efterlader en identificerbar ufuldstændig kørsel. Næste dags forsøg er en ny kørsel.

## 5. Kvalitet før aktivering

- Begge kilders konfigurerede høst skal være gennemført. Fejlede eller manglende sider er ikke et tomt, komplet katalog.
- ID’er er entydige; kilde-ID’er, null-værdier og sproglister bevares. CRID-konflikter holdes i karantæne.
- Kategorier behandles som kategorier. Vi udleder ikke genrer fra rubrikker og opfinder ikke manglende programlinks.
- Tilgængelighed beregnes ved den nye kørsels reference. Kendt udløbet indhold udelades; `unknown` bliver ikke til `available`. Dette dokumenterer fortsat ikke aktuel afspilning.
- Sammenlign antal, manglende felter, nye/ændrede/forsvundne ID’er og karantæne med forrige godkendte version.
- Forslag til indledende alarmgrænse: fald over 20 % i en kilde kræver manuel gennemgang før aktivering. Grænsen konfigureres og justeres efter de første komplette høster; den er ikke en nuværende kildegaranti.
- Et program, som mangler efter en fejlet eller ufuldstændig høst, slettes ikke fra det aktive katalog. En komplet, godkendt ny version kan fjerne det.

Første version bruger **samlet godkendelse af begge kilder**. Hvis ARD fejler, bliver den tidligere samlede version aktiv, selv hvis 3Cat lykkes. Rapporten viser præcist, hvilken kilde der fejlede. Vi indfører ikke skjult blanding af nye 3Cat-data og gamle ARD-data.

## 6. Versioner i MinIO og sikker udskiftning

```text
ebu/
  raw/3cat/<run-id>/...
  raw/ard/<run-id>/...
  datasets/psm-3cat-ard-<run-id>/
    catalogue.jsonl
    schema.json
    manifest.json
  indexes/<release-id>/
    3cat.pkl
    ard.pkl
    manifest.json
    # Senere eventuelt 3cat-dense.npz og ard-dense.npz
  releases/psm-daily/<release-id>.json
  releases/psm-daily/current.json
  refresh-runs/<run-id>/report.json
```

`<run-id>` er UTC-tid plus en unik del, så manuelle genkørsler ikke overskriver dagens tidligere data. Brug et datasetnavn uden skråstreger, kompatibelt med `dataset_name()`.

Katalog- og indeksversioner ændres aldrig efter publicering. Indeks får et separat manifest: tilføjes indeksfiler til det nuværende katalogmanifests `files`, vil den eksisterende loader afvise dem.

Publicér i denne rækkefølge: alle rådata/kandidatfiler → normaliseret dataset og dets manifest → indeksfiler og deres manifest → komplet releasemanifest → `current.json` som sidste enkeltobjekt. En fejl før sidste trin efterlader den gamle peger og eventuelt en uaktiveret kandidat; mapper/præfikser publiceres ikke atomisk.

Current-pegeren refererer til ét uforanderligt releasemanifest. Det binder det konkrete dataset sammen med **begge** indeks, kode-/konfigurationsfingerprint og eventuel embeddingmodel. Rollback ændrer kun pegeren til en tidligere verificeret release gennem samme publiceringsjob. Intet slettes automatisk i første version.

Forbrugeren læser pegeren én gang ved opstart og fastholder versionen gennem hele forsøget. En vedvarende service skifter først mellem forespørgsler efter download og validering af begge nye indeks. Første implementering kan tage nye data i brug ved næste processtart; vi genstarter ikke den fælles Ollama-service for at skifte katalog.

Eksisterende forsøg med eksplicit `MINIO_DATASET=psm-3cat-ard-v1` skal fortsat bruge dette snapshot. En ny, eksplicit release-indstilling introduceres til dem, der ønsker daglige data.

## 7. BM25 nu; BGE-M3 som næste trin

Ved cirka 7.000 poster starter vi med fuldt BM25-genbyg pr. godkendt katalog. Første prioritet er en enkel, verificeret daglig kæde. Uændret input og uændret kode/konfiguration kan genbruge et kompatibelt indeks.

Der skal skelnes mellem rå observationshash, normaliseret snapshot-hash og indeksfingerprint. Hentetid og tilgængelighedsberegning kan ændres, selv om titler og beskrivelser er identiske. Et nyt snapshot må ikke skjult genbruge gamle dokumentmetadata fra en pickle.

Indeksmanifestet registrerer dataset-ID og -hash, ordnede dokument-ID’er, felter/vægte, indeksformat, Python-/pakkeversioner og kodefingerprint. De nuværende picklefiler er interne artefakter fra vores egen kode; ved deling mellem workers verificeres også oprindelse, manifest, kontrolsum og kompatibel runtime. En kontrolsum alene gør ikke en fremmed pickle troværdig. [Python-dokumentation](https://docs.python.org/3/library/pickle.html).

For dense/hybrid er disse ekstra trin nødvendige:

1. Bekræft `bge-m3` på den eksisterende Ollama-server og et aftalt tidsrum til embeddingarbejde.
2. Send faktiske små batches: den nye `OllamaEncoder.encode` sender i dag hele `texts`-listen i ét kald, selv om retrieveren har en `batch_size`-parameter. Det tilpasses før en fuld daglig embeddingkørsel.
3. Genbrug kun embeddings, når dokumenternes identitet, rækkefølge, tekst, feltkonfiguration og model matcher. Samme antal poster er utilstrækkeligt; denne cachekontrol er styrket ved GitHub-integrationen.
4. Pin og registrér embeddingmodellens faktiske version/digest; modelnavnet `bge-m3` alene beskriver ikke en mulig senere ændring af samme tag.
5. Bevar de samme kilde-, varigheds- og sprogfiltre i begge søgegrene. Rå kildebeviser og streamadresser må ikke blive embeddingtekst.
6. Publicér en release, som eksplicit angiver `bm25` eller `hybrid`. Hvis dense fejler i et krævet hybridbuild, skiftes der ikke lydløst til en anden søgemetode.

Daglig datahøst kræver ingen generering med `gpt-oss` eller FunctionGemma. Kun dense-indeksering har behov for embeddingmodellen; BM25-kørslen er CPU-arbejde.

## 8. Leverancer og rækkefølge

| Trin | Leverance | Færdig når |
| --- | --- | --- |
| 0 | GitHub-opdatering på integrationsbranchen | `decisionmodel@8de7764` er flettet ind, konflikter løst og offline tests bestået. Den gamle clusterdeployment er tydeligt adskilt fra den nye GitHub-version. |
| 1 | Manuel `BUILD_INDEX` | Eksisterende MinIO-snapshot → begge BM25-indeks → upload → genindlæsning og søgning i rent arbejdsområde bestået. |
| 2 | Portable kildeadaptere og normalisering | Ingen faste Mac-/oktoberstier; én frisk, afgrænset 3Cat/ARD-kørsel kan valideres fra Jenkins. |
| 3 | Versioneret release og current-peger | Fejl, tomme/ufuldstændige kilder, afbrudt upload og rollback er testet; sidste gode version bevares. |
| 4 | Daglig trigger | En fuld manuel refresh er bestået; Jenkins viser korrekt næste starttid; timeren er aktiv på refresh-jobbet. |
| 5 | Dense/hybrid | BGE-M3, reelle batches, cachekontrol og modelspecifikke artefakter er verificeret på clusteret. |

Målrettede tests skal bl.a. dække ændret indhold med samme dokumentantal, ombyttede dokumenter, ændret feltkonfiguration/model, samme filtre i BM25/dense, fejlet enkeltkilde, manifestfejl og en afbrudt publicering. Offline tests dokumenterer ikke, at live API’er eller Ollama virker fra clusteret; det kræver de manuelle clusterkørsler ovenfor.

Hver refresh-rapport viser start/slut, status pr. kilde, fuldstændighed inden for valgt scope, nye/ændrede/forsvundne poster, valideringsfejl, indeksantal, aktiv version og seneste vellykkede kildehentning. En fejlet opdatering kan godt have fungerende søgning på gamle data; begge tilstande skal fremgå. En eventuel beskedkanal aftales med gruppen; der oprettes ikke automatisk Slack-/mailafsendelse.

## 9. Det gruppen skal have besked om

Vi kan bygge datajob, adaptere og indeks i integrationsbranchen uden at ændre deres nuværende modeljob. Vi skal koordinere følgende:

> Vi laver et separat Jenkins-job til daglig 3Cat/ARD-metadatahøst og indeksbygning. Første version bygger kun BM25 og bruger ikke Ollama. Kan I bekræfte, at `decisionmodel` fortsat er integrationsudgangspunktet? Til hybridversionen har vi brug for `bge-m3` på Ollama-serveren og et aftalt tidsrum til embeddingarbejdet. Jeres nye GitHub-`JenkinsFile` har allerede en `EMBEDDING_MODEL`-parameter, men Forgejo har sin egen `Jenkinsfile`, så vi skal sikre, at den kørende konfiguration faktisk svarer til den ønskede modelopsætning. Vi vil ikke køre START eller genstarte jeres container som del af datajobbet.
>
> Jenkins-controllerens SCM-loading fejlede med `Failed to exec spawn helper`. Vores separate job virker med checkout på en worker. Controller/JDK-fejlen skal undersøges af den, der driver Jenkins, og en eventuel genstart koordineres med jer.

Der er ikke påvist et behov for at omskrive deres modelpipeline for BM25. Dense kræver den rigtige embeddingmodel og kapacitet; deres nye `JenkinsFile` indeholder allerede model-pull-ændringerne. Vi skal ikke antage, at GitHub-filen allerede er udrullet i Forgejo/Jenkins.

## 10. Næste konkrete opgave

Implementér og kør **trin 1: `BUILD_INDEX` på `psm-3cat-ard-v1`**. Derefter forbindes de portable høstere og normalisering til refresh-jobbet. At aktivere cron alene ville ikke opfylde ønsket om nye data og et brugbart nyt indeks.
