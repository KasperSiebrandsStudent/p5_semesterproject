# Implementeringsplan: livestreams fra ARD og 3Cat

Dato: 11. november 2026. Status: ARD-live, indeks, søgekontrakt og Jenkins-pilot implementeret; første automatiske friske kæde afventer.
Arbejdsbranch: `codex/minio-integration`. Jonas ejer routing og modelprompter.


## Implementeringsstatus 11. november

- Implementering pushet på `codex/minio-integration` i GitHub-commit `76c96bf`.
- Jenkins `ebu-live-refresh` #2 bestod kl. 09.48 CET: 47 ARD-poster
  (12 kanaler, 35 events), verificeret MinIO-returkontrol af katalog og indeks,
  samt 51/51 direkte søgekontroller. De 96 offline regressionstests bestod.
- Piloten genbrugte observationer fra 10. november. Den er eksplicit markeret
  `historical_pilot=true`, `fresh_source_harvest_verified=false`. Den er ikke
  dokumentation for en ny netværkshøst eller aktuelt sendte programmer.
- Vores daglige VOD-job er sat til kl. 03.56 Europe/Copenhagen, første kommende
  kørsel 12. november. Det gemmer et byggespecifikt release-ID og starter derefter
  live-jobbet med `HISTORICAL_PILOT=false`. Konfigurationen er gemt; den samlede
  friske høst og automatiske overdragelse er endnu ikke kørt med denne ændring.
- 3Cat-adapteren er implementeret og testet. Den lokale XML har fire tjenester,
  men en aktuel, verificeret serviceliste-kilde mangler før publicering.
- Jonas' routingintegration, EPG/nu-og-næste og afspilningstest er stadig egne
  leverancer. Den eksisterende chat bruger ikke automatisk den nye live-facade.

Detaljer, kørselshenvisninger og driftsregler: [LIVE_OPERATIONS.md](LIVE_OPERATIONS.md).
Den oprindelige plan nedenfor beskriver også de resterende leverancer.

## 1. Formål og første leverance

Gør dokumenterede livekanaler og livebegivenheder søgbare sammen med vores
VOD-tilbud gennem en fælles søgegrænseflade. Bevar kildeidentitet, råsvar,
hentetid, kontrolsummer og tydelig forskel på kendt og ukendt metadata.

Første leverance kan besvare strukturerede søgninger som:

- Vis de kendte livekanaler fra ARD.
- Find livebegivenheder fra ARD om et bestemt emne.
- Find livekanaler fra 3Cat, når en aktuel kilde er verificeret.
- Søg efter et emne i både VOD og live med tydelig markering af indholdstypen.

Aktuel udsendelse på en kanal, programguide/EPG og bekræftet afspilning er egne
senere leverancer. En `player_live`-post beviser indholdstype, ikke at streamen
kan afspilles nu eller hvad der sendes i dette øjeblik. Planen ændrer ikke
Jonas' routingkode, de eksisterende modelprompter eller acceptkriterierne i
modeltesten. Søgegrænsefladen kan testes uden en sprogmodel.

## 2. Verificeret udgangspunkt

| Del | Fund og konsekvens |
| --- | --- |
| VOD | Jenkins refresh #5 bestod 11. november kl. 08.37 CET med 9.392 søgbare poster. Daglig frisk høst er planlagt til 03.56 Europe/Copenhagen. Første automatiske kørsel er endnu ikke dokumenteret. |
| ARD live | I den gemte indsamling fra 10. november blev 47 poster dokumenteret som live: 12 `PERMANENT_LIVESTREAM` og 35 `EVENT_LIVESTREAM`. Det er poster i vores høstscope, ikke en garanti for 47 forskellige kanaler eller fuld ARD-dækning. |
| Rådata | De 47 posters kildereferencer ligger i `excluded_live.json`; HTTP-log og råsvar ligger i MinIO under den konkrete refresh-run. De er et offline udviklingsgrundlag. |
| 3Cat | `data/collectors/threecat_service_seed.xml` indeholder service-ID'er, lineære tjenester, streamreferencer og programguide-endpoints. Filen er en lokal seed/reference, ikke en ny, verificeret livehøst. |
| Kontrakt | `data/collectors/schema.json` kræver `content_scope=vod`, og `data/psm.py` afviser andre scopes. Fjernelse af live-udelukkelsen alene er derfor ikke tilstrækkeligt. |
| Indeks/release | `retrieval/build_index.py` og `retrieval/release.py` forventer begge VOD-udbydere og faste indeksfiler. Live kræver eksplicit håndtering af scope, udbydere og manifest. |
| Søgning | Alle 26 direkte VOD-søgekontroller bestod; modeltesten bestod 1/27. Jonas håndterer den separate routingopgave. |

De faktiske observationstider fra 10. november bevares under udvikling. Lokale
referencefiler og genbehandlede svar får ikke en ny hentetid.

## 3. Arkitektur

Anbefalet løsning: behold den aktive VOD-release og tilføj en selvstændig
live-release. Genbrug BM25-kernen og validerings-/lagerprincipper, men giv live
egen kontrakt, publiceringssti og fejlrapport. Et live-problem må ikke blokere
eller udskifte en godkendt VOD-release.

```text
Daglig kildehøst → råsvar med dokumentation
    ├─ VOD-validering → VOD-indeks → releases/psm-daily/current.json
    └─ live-job med fast SOURCE_RELEASE
         → live-adaptere → live-validering → live-indeks
         → releases/psm-live/current.json

Struktureret søgning → scope-valg → VOD / live / begge → typede resultater
```

I første version udleder ARD-live-jobbet sine poster fra en fast, godkendt
VOD-refreshs gemte rådata. Det giver én netværkshøst og undgår at traversere
ARD to gange eller overskride den nuværende samlede kaldfrekvens ved parallelle
jobs. VOD fortsætter med at udelukke livestreams fra sit eget indeks.

Ved kombineret søgning indlæses og valideres hver release én gang. Et svar eller
eksperiment gemmer begge release-ID'er. De kan have forskellige hentetider;
det må ikke præsenteres som ét samtidigt høstet snapshot.

## 4. Datakontrakt for live v1

Opret `data/schemas/live_v1.json` og en eksplicit `read_live_catalogue`-indgang.
Bevar VOD-skemaet og VOD-læserens nuværende standardadfærd. Del fælles hjælpere,
hvor det giver mening, uden at live kan glide ind gennem VOD-læseren.

| Felt | Regel |
| --- | --- |
| `id` / intern `uid` | Stabil, scope-adskilt nøgle, fx `live:ard:mediathek:<source_id>` eller `live:3cat:dvbi:<service_id>`. Bevar det oprindelige ID separat. Ingen titelbaseret sammenlægning. |
| `source_psm`, `source_system`, `source_id` | Eksplicit udbyder, interface og uændret kilde-ID. Identiske kanalnavne fra forskellige kilder er ikke bevis på samme tjeneste. |
| `content_scope` | Altid `live` i denne kontrakt. |
| `live_kind` | `channel` eller `event`, med belæg i kildetype. Uklar klassifikation kommer i karantæne. |
| `title`, `description`, `categories` | Kun kildebelagt tekst. Beskrivelse må være ukendt; titel og stabil identitet kræves for søgbarhed. Kategorier bliver ikke automatisk genrer. |
| `service_id`, `service_name` | Kildebelagt kanaltilknytning; ellers null. Ingen sammenkobling alene ud fra titel. |
| `scheduled_start`, `scheduled_end` | Kun eksplicit planlagt start/slut i UTC. Ikke stream-tokenets udløb eller VOD-tilgængelighed. |
| `temporal_status` | `upcoming`, `within_scheduled_window`, `ended` eller `unknown`, beregnet ved et gemt vurderingstidspunkt. Er ikke bevis på igangværende afspilning. |
| `audio_languages`, `subtitle_languages`, `age_min`, `geo` | Samme betydning af ukendt som i VOD. Sprog udledes ikke af kanalnavn, platform eller tekst. |
| `duration_s` | Null for kanaler. En eventvarighed må kun bruges, hvis kilden angiver den eksplicit; en tidsplan er ikke i sig selv en bekræftet indholdsvarighed. |
| `programme_url`, `links` | Typede, kildeangivne adresser. Programside, stream og HbbTV-adresse holdes adskilt. Links må ikke konstrueres ud fra ID. |
| `playback_tested` | `false` i første version. Ingen download af video, manifests eller undertekster. |
| `retrieved_at`, `provenance`, `raw` | Faktisk observationstid, kilde-URL, raw-fil og SHA-256. Hver ekstra kildeobservation har egen dokumentation. |
| `quality_status`, `recommendation_eligible`, eksklusionsårsager | Skemavalidering og eksplicit kvalitets-/tidsregel. Ukendt afspilning bliver aldrig til en positiv afspilningsgaranti. |

En live-event og en senere VOD-udgave kan have hver sin identitet. De forbindes
kun, hvis kilden giver et verificerbart relationelt ID. Et programs tidsplan
på en kanal er en tredje entitet i den senere EPG-leverance.

Live-katalogets schema-version og release-manifest versioneres eksplicit. En
ARD-only pilot er tilladt med `included_providers=["ard"]` og dokumenteret
3Cat-status; tomme 3Cat-indeks bruges ikke som bevis på en gennemført høst.

## 5. Arbejdspakker og rækkefølge

### A. Kortlæg og lav testgrundlag

1. Læs kun de relevante live-råsvar fra det arkiverede refresh-run, gennem
   eksisterende Jenkins/MinIO-adgang. Gem reference til det uforanderlige run.
2. Kontrollér SHA-256, HTTP 200, request-ID og `player_live`-ID. Kortlæg felter
   for både permanente streams og events. De 47 er forventningen for denne
   fixture, ikke et fast antal ved kommende høster.
3. Lav små, repræsentative testfixtures for begge typer samt konflikter og
   manglende felter. Gem ikke credentials eller tidsbegrænsede streamtokens
   i Git. Sanitiserede fixtures skal markeres som testdata.
4. Undersøg 3Cats seed og identificér den oprindelige service-listes kilde og
   aktuelle format. En ny livehøst kræver en faktisk verificeret metadata-URL.
   Hvis det ikke kan verificeres, starter piloten med ARD og angiver 3Cat
   som ikke integreret. Seed-filen må ikke bruges som frisk live-dokumentation.

**Færdig:** feltmapping, kildescope, identitetsregler og fixtures er dokumenteret.
Ingen ændring i aktive kataloger eller Jenkins-tidsplaner.

### B. Implementér adaptere og validering

- Tilføj `data/collectors/live_ard.py`, som normaliserer verificerede live-råsvar
  og deres katalogobservationer. Genbrug beviskontrollen i `ard_quality.py`.
- Tilføj `data/collectors/live_threecat.py`, når servicekilden er verificeret.
  Bevar service-ID, navn, kanalreferencer og eksplicit deklarerede egenskaber.
- Tilføj `data/live.py`, schema og en ren normaliseringsindgang. Intet netværk
  eller skrivning ved import. Input/output og vurderingstid gives eksplicit.
- Gem både søgbart katalog og rapport over udeladelser, konflikter og karantæne.
  Livestatus afgøres ved det relevante reference-/forespørgselstidspunkt.

**Færdig:** offline-normalisering virker for begge ARD-typer; identitetskonflikt,
tamperede råsvar og ugyldig metadata afvises. VOD-regressionstests består.

### C. Byg og publicér selvstændige live-indeks

- Tilføj `data/prepare_live.py`, `data/live_refresh.py` og
  `retrieval/build_live_index.py`; genbrug fælles kode frem for at duplikere
  hele VOD-implementeringen.
- Udvid MinIO-hjælpere med eksplicit live-validering. Et live-dataset skal ikke
  gennem `read_catalogue` med dens VOD-krav. VOD-standarderne bevares.
- Byg BM25 pr. faktisk inkluderet udbyder. Live-manifestet angiver filnavne,
  udbydere, schema-/kode-/konfigurationsversion, kataloghash og dokumentantal.
  Live-loaderen kræver ikke de to faste VOD-indeks.
- Download kandidaten til et rent område, kontrollér hash og indlæs indeksene.
  Kør direkte kilde-, type-, titel- og metadatafilterkontroller uden modelkald.
- Publicér uforanderlige artefakter først og live-current som sidste trin.

Foreslåede stier i bucket `ebu`:

```text
live-runs/<run-id>/report.json
live-runs/<run-id>/evidence-manifest.json
live-runs/<run-id>/quarantine.json
datasets/psm-live-<run-id>/{catalogue.jsonl,schema.json,manifest.json}
indexes-live/<index-id>/{ard.pkl,3cat.pkl,manifest.json}
releases/psm-live/<run-id>.json
releases/psm-live/current.json
```

Indeksfiler findes kun for inkluderede udbydere. Evidence-manifestet binder
kandidaten til det konkrete `SOURCE_RELEASE`, raw-prefix, originale hentetider
og råsvarenes hashes. Kildereferencer skal kunne opløses så længe releasen
bevares; rådata må ikke slettes alene ved Jenkins' build-retention.

**Færdig:** en manuel ARD-pilot kan bygges, uploades, downloades og søges i.
En fejlet live-publicering efterlader både live-current og VOD-current intakte.

### D. Lever søgekontrakten til Jonas

Aftal felter og eksempler med Jonas allerede efter arbejdspakke A, så han kan
arbejde parallelt. Routingens modelvalg, prompts og tekstfortolkning ejes af Jonas.
Vi leverer skema, validering, indeksadgang og strukturerede testeksempler.

Eksempel på normaliseret søgeanmodning ved denne grænse:

```json
{
  "query": "news",
  "filters": {
    "source": "ard",
    "content_scope": "live",
    "live_kind": "channel"
  }
}
```

- `content_scope`: `vod`, `live` eller `all`; manglende felt bevarer den
  eksisterende VOD-standard. `all` er en søgeindstilling, ikke en posttype.
- `source`: `3cat` eller `ard`. En værdi som `3` afvises ved grænsen.
- `live_kind`: `channel` eller `event`; kun gyldigt ved en ren live-søgning.
- Eksisterende sprog-, kategori- og aldersfiltre bevarer deres præcise betydning.
  Et varighedsfilter matches kun mod eksplicit kendt `duration_s`; en kanal med
  ukendt varighed opfylder ikke automatisk et krav om under 30 minutter.
- Ukendte filterfelter/værdier og modstridende scopes giver en struktureret
  valideringsfejl. Et manglende live-katalog må ikke skjult blive til VOD-resultater.

Tilføj en søgefacade, foreslået `retrieval/catalogue_search.py`, med samme
`.search(filled, limit_per_source=...)`-form som den eksisterende orchestrator
forventer. Facaden vælger VOD/live ud fra strukturerede felter og bruger en
`retrieval/live_release.py`-loader til live. Nye XML-feltspecifikationer og
mapping fra requestskema til `filled` aftales med Jonas før integration.

Resultater bevarer udbydernøgler, score og eksisterende poststruktur med `uid`,
`title`, `source_psm` og proveniens. `content_scope` er med i hver post. Ved
`all` kombineres kandidater fra de fastlåste releases med dokumenteret rangering
(RRF), ikke direkte sammenligning af rå BM25-scores fra forskellige indeks.

Tilpas resultatformatteringen i retrieval-laget, så Jonas' svarmodel får
indholdstype, kanalkobling, eventtider, ukendte felter og observationstid.
Streamtokens sendes ikke til modellen. En eksisterende proces beholder sine
release-versioner gennem hele forespørgslen; ingen Ollama-genstart er nødvendig.

**Færdig:** Jonas kan aflevere ovenstående request og få typede, kildebelagte
resultater på clusteret. Alle grænsefladetests kan køres uden hans router.

### E. Kobl på Jenkins og indfør daglig drift

Opret `Jenkinsfile.live` og separat job `ebu-live-refresh`, indledningsvis på
Worker 2 med eksisterende MinIO-credential, eget workspace, CPU-BM25 og
`disableConcurrentBuilds()`. Jobbet får en obligatorisk `SOURCE_RELEASE`.
Kun dette job må skrive til live-current; manuelle og automatiske publiceringer
bruger samme job.

1. Første kørsel er manuel på et konkret arkiveret, godkendt kilde-run. Gamle
   observationer må gerne bruges til en markeret historisk pilot; de opfylder
   ikke en test af frisk daglig datahentning.
2. Efter pilot og kontrol af en frisk kildehøst tilføjes en downstream-start
   i vores eget VOD-refresh-job, kun efter dets succes. Det konkrete release-ID
   overføres fra buildets rapport, ikke ved at gætte på den nyeste mappe eller
   genlæse en current-peger senere. Jobbet skal validere release/report/hash.
3. Downstream-kørslen er asynkron og dens fejl ændrer ikke den allerede godkendte
   VOD-kørsels resultat. Live-jobbet har ikke samtidig en separat daglig cron.
4. Første daglige live-opdatering følger dermed VOD-høsten, som starter 03.56.
   Live færdiggøres senere; 03.56 er ikke et løfte om færdige live-data.
5. Nye 3Cat-metadatakald indføres først med dokumenteret kilde og et fælles
   kaldbudget. ARD får ingen ekstra fuld traversal i første version.

Hvis upstream fejler, kommer der ingen ny live-release. Forbrugeren viser de
faktiske observationstider og markerer gamle data som stale efter en eksplicit,
konfigureret grænse. Forslag til kanaloversigten er 36 timer ved daglig høst;
det er en driftsregel, som skal afprøves. Stale data bruges ikke som belæg for
"sendes lige nu". Kendt afsluttede events udelades ved forespørgselstidspunktet,
selv om en ny indeksering endnu ikke er gennemført.

**Færdig:** en rigtig frisk høst udløser live-jobbet, begge versioner kan spores,
og live-fejl bevarer sidste godkendte live-release uden at skade VOD.

## 6. Tests og acceptkriterier

| Kontrol | Forventning |
| --- | --- |
| Kendt ARD-fixture | 47 dokumenterede liveposter kan klassificeres og gøres rede for; fremtidige antal er dynamiske. |
| Identitet og bevis | Forkert request-/player-ID, bodyhash eller HTTP-status kan ikke aktiveres som verificeret live. |
| Manglende metadata | Ukendt lydsprog, tekstning, alder, varighed eller link udfyldes ikke ved gæt. |
| Tid | UTC og faktisk hentetid bevares. Test før/under/efter eksplicit eventvindue samt manglende/conflicting tider. |
| Scope | VOD-standard giver kun VOD; live giver kun live; all bevarer typemarkering og begge release-ID'er. |
| Filter | ARD/3Cat, channel/event, deklareret sprog og varighed håndhæves; ugyldige værdier afvises. |
| Round trip | Katalog og indeks kan downloades til et rent workspace og give samme kontrollerede resultater. |
| Fejl/rollback | Ufuldstændig kilde, valideringsfejl, tomt kanaludtræk eller indeksfejl ændrer ikke current. Forventet tomt eventudtræk tillades kun efter fuldført discovery og dokumenteret regel. |
| VOD-regression | Eksisterende VOD-loader, skema, release, indeks og direkte kontroller fungerer uændret. |
| End-to-end | Når Jonas' router er klar, testes naturlige spørgsmål mod samme strukturerede facit. Modelkvalitet rapporteres separat fra data-/indekskvalitet. |

En kendt fixture er ikke bevis på frisk source-dækning. Et uændret datasæt ved en
senere frisk høst er tilladt, når requestlog, hentetider og fuldført discovery
dokumenterer en faktisk gennemført indsamling. Live-kanaler og kortvarige events
skal have forskellige regler for antalændringer; VOD's 20 %-grænse genbruges
ikke automatisk som godkendelsesregel for begge typer.

## 7. Udrulning og tilbagerulning

Implementér i små commits på vores branch: kontrakt/fixtures → adaptere →
MinIO/indeks → søgefacade → Jenkins → integration med Jonas. Ingen merge til
fælles branches og ingen ændring i `run_local_model` under pilotarbejdet.

Før live vælges af normale forespørgsler, gennemføres mindst én manuel pilot,
en frisk kildehøst med downstream-live-publicering og et rent download/reload.
Gem kilde-/release-ID'er, Git-commit, dækning, udeladelser og tests i rapporten.
Tilbagerulning sker via samme publiceringsjob til en verificeret gammel
live-release. Ved behov deaktiveres live-valget i søgefacaden; VOD bliver ved
med at bruge sin eksisterende release. Ingen automatisk sletning i første version.

Planen ændrer ikke den eksisterende godkendelse af den ene ARD HTTP 500-post.
Live får ikke en generel tilladelse til at springe kildefejl over. Den nuværende
VOD-release og dens dokumenterede undtagelse er fortsat særskilt.

## 8. Senere leverance: programguide og "hvad sendes nu?"

Efter et stabilt live-katalog undersøges de faktiske programguidekilder for hver
udbyder. 3Cats seed indeholder referencer til schedule/program_info, men deres
aktuelle adgang, scope, ID-relationer og tidsbetydning skal verificeres.
ARD-live-metadata alene er ikke en fuld programguide.

EPG får egne udsendelses-ID'er, service-referencer, start/slut, observationstid
og proveniens. "Nu" afgøres ved forespørgslens UTC-tid og en friskhedspolitik;
hvis en kanal ikke har tilstrækkelig frisk programguide, svares at det aktuelle
program er ukendt. Foreslået forsøg er opdatering hvert 10.–15. minut, kun efter
måling af svartider, kildens begrænsninger og samlet kaldbudget. Hyppige opdateringer
må ikke starte en fuld VOD-høst eller kollidere med den daglige indsamling.

## 9. Arbejdsdeling og næste konkrete skridt

| Ansvar | Leverance |
| --- | --- |
| Vores integration | Live-kilder, datakontrakt, normalisering, beviskontrol, MinIO, BM25, søgefacade, Jenkins og direkte tests. |
| Jonas | Routing, modelprompter og oversættelse af naturlige spørgsmål til den aftalte søgekontrakt. |
| Fælles afstemning | Scope-standard, felt-/enum-navne, fejlsvar, resultatformat og eksempler med forventede filtre. |

Næste konkrete skridt er arbejdspakke A og et kort kontraktdokument/fixtures til
Jonas. Derefter kan vi udvikle live-datadelen, mens han arbejder på routing.
Der er ikke aktiveret et live-job, ændret en tidsplan eller implementeret live
som del af udarbejdelsen af denne plan.
