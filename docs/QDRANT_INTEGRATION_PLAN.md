# Plan: Qdrant i Docker på Daki-clusteret

Dato: 11. november 2026. Status: fuld VOD-import og opt-in hybridintegration implementeret; se driftsstatus for resterende acceptpunkter.
Arbejdsbranch: `codex/minio-integration`. Planen ændrer ikke den igangværende høst.

## Fuld integration

9.672 VOD-poster er importeret og alle vectors/payloads kontrolleret. Et fuldt
cachegenbyg krævede ingen nye dokument-embeddings. 27/27 direkte kontroller og
110 offline tests bestod. Det separate Jenkins-job publicerer hybridbundle,
snapshot og cache i MinIO. Vores daglige job er konfigureret til at starte det
med den præcise godkendte source-release. Første planlagte cron-kørsel, komplet
disaster-restore og en relevansbedømt semantisk evaluering er stadig særskilte
acceptpunkter. Den eksisterende chat/router er ikke skiftet automatisk.

Se [QDRANT_OPERATIONS.md](QDRANT_OPERATIONS.md) og [HTML-guiden](EBU_PIPELINE_GUIDE.html).

## Tidligere pilotstatus

11. november: Qdrant 1.20.0 kører isoleret på Worker 2. 10 ARD- og 10 3Cat-poster
er importeret med BGE-M3 (1.024 dimensioner). 22 kontroller bestod før og efter
genoprettelse af containeren samt efter snapshot-restore. Ingen aktiv søgerelease
er ændret. Se [pilotens driftsvejledning](../deploy/qdrant/README.md).

## Anbefalet første løsning

Kør én vedvarende Qdrant-container på en udvalgt Daki-node med Docker Compose.
Brug Qdrant til dense vectors, behold eksisterende BM25, og kombiner de to
resultatlister med projektets RRF. Start med ARD/3Cat VOD; tilføj live gennem
den separate livekontrakt efter den første godkendte integration.

MinIO forbliver det varige kildearkiv og lager for kataloger, release-manifester,
embedding-cache og backups. Qdrants aktive storage skal være en disk med et
understøttet POSIX-filsystem og blokadgang, fx lokal SSD. Et Docker-volume skal
kontrolleres for sin faktiske backing storage: hverken S3/MinIO, s3fs eller NFS
må bruges som Qdrants aktive storage. [1]

En enkelt container er et passende første trin til vores projekt. Den er et
enkelt fejlpunkt og giver ikke høj tilgængelighed; genstart og gendannelse testes.

## Udgangspunkt i projektet

- `retrieval/dense.py` bruger BGE-M3 via Ollama og gemmer vectors i `.npz`.
  Standard-endpoint i koden er `http://172.24.198.45:11434`.
- `retrieval/bm25.py` har allerede dense retrieval og RRF, men dense er slået
  fra som standard. Muligheden i koden er ikke bevis på aktivering i produktion.
- `retrieval/catalogue_search.py` adskiller VOD, live og kombinerede søgninger.
- VOD og live har hver deres MinIO-release og publiceringskontrol.
- Senest dokumenterede VOD-katalog har 9.392 poster. Det er et planlægningsgrundlag;
  antal og release-ID aflæses på ny ved pilotstart.
- Jonas ejer routing og modelprompter. Kasper arbejder med retrieval. Adapteren
  skal aftales med hans grænseflade, så vi ikke bygger konkurrerende søgeveje.

## Arkitektur og ansvar

```text
Daglig Jenkins-høst -> verificeret katalog + BM25 + immutable MinIO-release
                                      |
                           eksakt SOURCE_RELEASE
                                      v
Separat Qdrant-build -> tekstmapping -> embedding-cache -> Ollama/BGE-M3
                                      |
                                      v
                      ny Qdrant-collection -> kontroller
                                      |
                                      v
                     godkendt hybrid-release i MinIO

Struktureret forespørgsel fra Jonas
  -> samme filtre -> BM25 og Qdrant -> RRF -> fælles typet resultat
```

Qdrant er vektordatabasen. Embeddings beregnes uden for Qdrant via vores encoder.
Første Qdrant-container kører på CPU; embedding-jobbet kan bruge den eksisterende
Ollama-tjeneste. Dens faktiske GPU-brug og belastning måles før større batchkørsel.
Ingen ændring af eller genstart af gruppens modelcontainer indgår i denne plan.

## Fase 1: Kontroller node og lav Docker Compose

1. Kontroller Docker/Compose, ledig disk og RAM, filsystemtype, backupmulighed,
   portkonflikter og forbindelse fra Jenkins og søgeklienten. Worker 2 er første
   kandidat, ikke en besluttet placering før kontrollen. Undgå at placere data
   i en flygtig Jenkins-workspace eller på et delt NFS-home.
2. Opret `deploy/qdrant/compose.yaml`, konfigurationsfil og `.env.example`.
   Brug officiel Qdrant-image med en testet, fast version og digest, ikke `latest`.
   Fastlås en kompatibel `qdrant-client`-version i en separat requirements-fil.
3. Opret vedvarende volume til `/qdrant/storage` og plads til snapshots.
   Sæt restart-policy, logrotation og foreløbige CPU/RAM-grænser. Et udgangspunkt
   til måling er 2 CPU og 4 GiB RAM; endelig størrelse bestemmes af piloten.
4. Brug REST på intern port 6333. Åbn kun gRPC 6334, hvis klienten skal bruge det;
   der er ikke behov for intern cluster-port 6335 i denne single-node-installation.
5. Begræns adgang til nødvendige clusterklienter. Brug API-nøgle gennem Jenkins
   Credentials og beskyttet runtime-konfiguration; ingen nøgler i Git eller logs.
   Brug read-only adgang til søgeklienten og separat skriveadgang til publisheren,
   i det omfang den valgte version understøtter det. Afklar TLS eller SSH-tunnel
   for klientadgang, så API-nøgler ikke sendes ubeskyttet over uvedkommende netværk.
6. Kontroller readiness fra Jenkins og fra den faktiske applikationsklient.

Accept: containeren starter, er tilgængelig fra de rette klienter, og testdata
overlever genoprettelse af containeren med samme volume. Deploy- og destroy-
kommandoer skal tydeligt adskille containerlivscyklus fra sletning af datavolume.

## Fase 2: Reproducerbar embedding-kontrakt og import

Opret `retrieval/qdrant_store.py` og `retrieval/build_qdrant_index.py`.

- Første pilot: 10 verificerede VOD-poster fra hver udbyder, derefter hele den
  valgte VOD-release. Live tilføjes senere fra en navngiven godkendt live-release.
- Brug én collection pr. scope og release, fx `ebu_vod_<run>` og
  `ebu_live_<run>`. Begge udbydere kan ligge i samme scope-collection.
- Én point pr. katalogpost, med deterministisk UUID ud fra scope, udbyder og
  stabil kildeidentitet. Bevar katalogets originale `uid` og kilde-ID i payload.
  En genkørsel af samme build skal være idempotent.
- Payload: identitet, kilde, scope, titel, beskrivelse, godkendte kategorier,
  sprog, alder, varighed og tilgængelighed samt katalog-release-ID. Live har også
  live_kind, dokumenterede tidsfelter og faktisk retrieved_at. Ukendt metadata
  forbliver ukendt. Rå kildefiler og tokenbærende stream-URL'er sendes ikke med.
- Versionér tekstmappingen. Genbrug `movie_text`-princippet og YAML-felter til VOD;
  live får sin egen eksplicitte mapping. Log hvilke felter der faktisk indgår.
- Fastlås modelidentitet/digest, encoder-version, tekstnormalisering og eventuel
  truncering. Samme behandling skal gælde ved dokument- og query-embeddings.
- Mål den faktiske vektordimension fra encoder-output. Opret collection med den
  dimension og cosine distance; afvis tomme/ikke-finite vectors og afvigende
  dimensioner. Hardcod ikke dimension ud fra modelnavnet alene.
- Gem cache i MinIO efter modelidentitet + mapping/version + teksthash. Genbrug
  uændrede vectors ved næste release; payload kan stadig opdateres. Cache-manifest
  skal forbinde tekst, vektor og kildeidentitet med kontrollerbare hashes.
- Upload i begrænsede batches med timeout, begrænsede retries og kontrol af
  serverens bekræftelse. Ingen initial fuld embeddingbygning ved chat-opstart.
- Opret payload-indekser til de faktiske filtre, fx kilde, scope, live_kind,
  sprog og numeriske/tidsbaserede felter. Dokumentér null-/manglende-felt-semantik.

Accept: præcis match mellem godkendte input-ID'er og Qdrant-ID'er, korrekt antal
pr. udbyder, korrekte payloads, dimension og modelidentitet samt dokumenteret
genkørsel og cachegenbrug. Metadata med manglende embedding skjules ikke som
en fuldstændig import; build fejler eller har en på forhånd aftalt eksklusionsregel.

## Fase 3: Søgning med BM25, Qdrant og RRF

Opret `retrieval/qdrant_search.py` med samme resultatkontrakt som vores facade.
Den vælges via ny eksplicit retrieval-konfiguration, ikke via DATA_BACKEND, som
allerede beskriver kataloglager. Standard forbliver nuværende BM25 under piloten.

1. Modtag den validerede strukturerede forespørgsel fra den eksisterende grænseflade.
2. Lav query-embedding med præcis den model/tekstkontrakt, releasen blev bygget med.
3. Anvend samme kilde-, scope-, sprog-, alders- og varighedsregler i begge søgegrene.
   Dense-filtre skal være med i Qdrant-forespørgslen før top-k. Sen efterfiltrering
   alene kan ellers fjerne alle kandidater, selv om gyldige resultater findes.
4. Genberegn live-eventers udløb og metadatafriskhed ved query-tid. Unknown schedule
   er ikke bevis for, at et program sendes nu. Match samme regler som live-facaden.
5. Hent et målbart kandidatantal pr. gren/udbyder, fusionér med projektets RRF,
   og deduplikér efter scope + kildeidentitet. Fastlæg kandidattal ved evaluering.
6. Returnér typede resultater, kilde, scope og release-ID'er. Jonas kan tilkoble
   routing uden at få Qdrant-specifikke detaljer ind i modelkontrakten.

Første version flytter ikke BM25 til Qdrant. Sparse/BM25 i Qdrant kan evalueres
som et separat senere trin; ellers ændrer vi både lagring og lexical scoring
samtidig og mister en klar sammenligningsbaseline. Qdrant har også sin egen
Query API til hybrid fusion, men vi behøver den ikke til første version. [2]

## Fase 4: Daglig Jenkins-integration og sikker publicering

Opret et separat `ebu-qdrant-build` med `Jenkinsfile.qdrant` og fast worker-label.
Jobbet køres efter en godkendt katalog-release og får dens eksakte ID. Det følger
ikke en skiftende current-pointer midt i et build. Indledningsvis manuel pilot;
derefter kobling til vores egne refresh-jobs, når kontrollen er bestået.

For hver kørsel:

1. Lås publisheren, så to builds ikke konkurrerer om samme aktive hybrid-release.
2. Hent og verificér det navngivne katalog og det tilhørende BM25-indeks fra MinIO.
3. Byg en ny kandidatcollection, genbrug cache og beregn kun manglende embeddings.
4. Kontrollér ID'er, antal, filtre og søgninger. Afvent at nødvendig indeksering er
   klar; validér svartider efter build, ikke alene at uploaden blev accepteret.
5. Gem immutable hybrid-manifest med collectionnavn, Qdrant-version, input-release,
   BM25-release, modeldigest, dimension, mappinghash, cachehash og testrapport.
6. Aktivér først derefter én hybrid-current-pointer i MinIO. Søgeklienten indlæser
   manifestet én gang og bruger det konkrete collectionnavn og matchende BM25-release.
7. Bevar den tidligere godkendte collection og manifest til rollback.

Der er ingen fælles transaktion mellem Qdrant og MinIO. Derfor bygger vi færdige,
immutable kandidater først og bruger én pointer som publiceringsbeslutning.
VOD-current må gerne opdateres uafhængigt, mens hybrid-current fortsat peger på
sit ældre, fuldt validerede sæt. Klienten må ikke blande det nye BM25-indeks med
gamle Qdrant-vectors. Ved kombineret live/VOD fastlåser manifestet begge scopes
og oplyser deres forskellige observationstider.

Qdrant-aliaser kan senere være et administrativt supplement. De er ikke vores
tværgående transaktion eller eneste kilde til releaseidentitet.

Ved Qdrant-/encoder-fejl beholdes seneste godkendte hybrid-release. En eksplicit
BM25-fallback bruger den samme fastlåste katalog-release og returnerer synlig
retrieval_mode/fallback_reason; den skifter ikke tavst til seneste VOD-current.
En fejl i embeddingbygning ændrer ikke godkendelsen af VOD-høsten.

## Fase 5: Kontroller, evaluering og drift

Før aktivering kræves:

- Pilot med 20 poster, derefter komplet godkendt VOD-release og separat livepilot.
- Filtre testes før top-k; korrekt adskillelse af ARD/3Cat og VOD/live; unknowns,
  udløb og sletninger håndteres korrekt. Slettede poster findes ikke i ny release.
- BM25, Qdrant og hybrid sammenlignes på samme fastlåste katalog og engelske/
  danske spørgsmål. Lav vurderede relevante ID'er og mål Recall@k/nDCG@k samt
  p50/p95 svartid. Direkte retrieval vurderes separat fra modelrouting.
- Et indledende målepunkt er p95 under 2 sekunder for varm retrieval inklusive
  query-embedding; det er et forslag, ikke et lovet eller målt resultat.
- Genstart, tabt encoderforbindelse, Qdrant-timeout, afbrudt upload, modelmismatch,
  korrupt cache og afbrudt publicering må ikke aktivere en delvis release.
- Rollback til konkret tidligere manifest og collection demonstreres.
- Snapshot gemmes i MinIO med checksum; restore til en isoleret container afprøves.
  Collection-snapshots indeholder ikke aliaser, så manifests og alias-konfiguration
  skal sikres særskilt. [3]
- Følg containerstatus, readiness, disk/RAM, build-varighed, embeddingcache-hitrate,
  antal fejl og alder på aktive release. En daglig plan er ikke bevis på frisk data.

Retention fastlægges efter måling af størrelse: behold mindst aktiv og tidligere
godkendte release. Slet aldrig collection, som et aktivt/pinnet klientmanifest
stadig refererer til. Første version foretager ingen automatisk oprydning.

## Filer, rækkefølge og overlevering

Forventede nye filer:

- `deploy/qdrant/compose.yaml`, konfiguration og `.env.example`.
- `requirements-qdrant.txt`.
- `retrieval/qdrant_store.py`, `build_qdrant_index.py`, `qdrant_search.py`.
- Hybrid-release-manifest/schema og eksplicit backendvalg i søgefacaden.
- `Jenkinsfile.qdrant`, integrationstests og evaluering med fastlåste input.
- Driftsvejledning med start, backup, restore og rollback.

Implementér først node/Compose og 20-posters pilot. Derefter fuld import,
hybrid-evaluering, daglig pipeline og til sidst liveudvidelsen. Containerstart
alene er ikke en færdig søgeintegration.

Før implementering skal vi fastlægge konkret node/disksti efter kapacitetskontrol,
den testede Qdrant-/klientversion, den faktiske BGE-M3-modelidentitet og aftalen
med Kasper om retrieval-adapteren. Jonas får en stabil søgekontrakt; hans routing
ændres ikke af denne plan. 3Cat-live-kildetesten er en separat dataopgave og
behøver ikke blokere Qdrant-piloten med de eksisterende VOD-data.

Ændringer til gruppens fælles pipeline er ikke nødvendige til piloten. Når hybrid
skal bruges af deres app, skal de konfigurere QDRANT_URL, beskyttet read-adgang,
OLLAMA_HOST og hybrid-release-valg samt afhængigheder/adapter. Konkrete navne
fastlægges i implementeringen. Credentials oprettes uden at sende værdier i chat.

## Officielle kilder

Kontrolleret 11. november 2026. Versionafhængige detaljer verificeres igen, når
den konkrete imageversion fastlåses.

1. [Qdrant installation: Docker, lagring og netværk](https://qdrant.tech/documentation/installation/).
2. [Qdrant hybrid queries](https://qdrant.tech/documentation/search/hybrid-queries/).
3. [Qdrant snapshots og restore](https://qdrant.tech/documentation/operations/snapshots/).
