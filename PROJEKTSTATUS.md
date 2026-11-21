# Fælles projektstatus

Senest opdateret: 16. oktober 2026.

## Projekt og mål

Semesterprojekt om filmsøgning og anbefalinger. Den aktuelle udvikling vedrører
en separat BM25-pipeline med 1.000 syntetiske DAKI-film oven i det eksisterende
filmkatalog. Brugeren ønsker at arbejde videre fra både VS Code og ChatGPTs
desktopapp med samme projektmappe.

## Mapper

- `rag_experiment/`: oprindelige RAG-eksperimenter og en lokal kopi af Kaggle-data.
- `bm25/`: oprindelig BM25-pipeline, nu med indgående ændringer til PSM-kilder,
  tracing og søgeorkestrering. Den separate syntetiske pipeline er bevaret.
- `bm25_med_syntetisk_data/`: separat kopi af scripts, med egne originale
  CSV-filer i `dataset/`, append-filer i `syntetisk_data/` og eget XML-katalog.

## Aktuel pipeline

`data/import_data.py` indlæser egne originaldata og syntetiske append-filer.
`links_small_append.csv` kombineres med den indlæste `links.csv`.
Der kontrolleres for ID-kollisioner og matchende syntetiske relationer.
Originalfilerne ændres ikke; tilføjelsen sker i hukommelsen.

`transform_to_dvbi.py` fletter data, fjerner dubletter på film-ID og skriver
`movies_dvb-i.xml`. `orchestrator.py` indlæser kataloget og kører
LLM → XML-søgefelter → BM25 og filtre → LLM-anbefalinger.

Kataloget indeholder 46.430 søgbare film, heraf 1.000 syntetiske.
Tre originale film-ID'er mangler titel og springes over ved XML-konvertering.
Syntetiske film har hverken ratings eller instruktørkrediteringer.

## Kørsel fra projektets rod

```sh
# Genbyg kataloget efter dataændringer.
conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/transform_to_dvbi.py

# Start interaktiv søgning med den model, der blev testet lokalt.
OLLAMA_MODEL=qwen3.5:4b conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/orchestrator.py

# Gentag LLM-evalueringen.
OLLAMA_MODEL=qwen3.5:4b OLLAMA_NUM_PREDICT=1500 conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/evaluate.py
```

Standardmodellen er fortsat `ministral-3:3b`, men den var ikke installeret ved
testen. `qwen3.5:4b` var installeret og blev brugt i stedet via miljøvariablen.

## Verifikation

Fem foruddefinerede cases er kørt både med manuelle søgefelter og gennem hele
LLM-pipelinen. Den afsluttende kørsel bestod 5/5 for søgning, gyldige XML-tags
og bevarelse af krævede filtre. Interaktiv opstart og `exit` er også testet.

Observerede problemer med XML-tags, engelske søgeord og ændrede personnavne
er håndteret i den separate pipeline. Parseren kan rette små navneændringer
tilbage til næsten identiske fraser i brugerens spørgsmål.

Se `bm25_med_syntetisk_data/PLAN_OG_RESULTATER.md` for resultater og begrænsninger.
Fem cases brugt under fejlretning er en funktionskontrol, ikke en uafhængig
evaluering af generel kvalitet. Genererede svar kan stadig have små fejl.

## Samarbejde mellem desktop og VS Code

Åbn samme lokale projektmappe i begge programmer, og brug Codex i desktopappen
for synkronisering med Codex-udvidelsen. Slå IDE context til efter behov.
Adgang til delte filer og adgang til en bestemt chats historik er forskellige
ting. Denne fil giver et fælles udgangspunkt til nye chats; den synkroniserer
ikke beskeder eller styrer andre aktive chats.

Desktopopsætningen er endnu ikke verificeret. Forsøg på at tilgå appens
brugerflade via computerstyring fejlede, før appen kunne inspiceres.
Brugeren skal derfor vælge samme lokale mappe i desktopappen.

## Muligt næste faglige arbejde

Lav et større, separat testsæt med nye temaer og kombinationer af filtre,

## Ny strukturelt layout og nye filer

- `data/`: indeholder funktioner til at hente, validere, indlæse og flette data.
- `models/`: pakker LLM‑logik og et interface til at generere svar.
- `retrieval/`: indeholder en minimal BM25‑wrapper for de to PSM‑kilder.
- `config/`: indeholder én YAML-fil pr. komponent for data, kilder, BM25,
  dense retrieval, fusion, modeller, orkestrering og evaluering.
  `config/sources.yaml` mapper hvert kildes egne feltnavne til projektets
  standardfelter, så en kilde med `beschrijving` kan mappes til `description`.
- `orchestrator.py`: en interaktiv chat‑loop der kombinerer alle ovenstående moduler og har et hook til beslutningsmodellen.

Denne struktur giver klare, kortfattede moduler, som kan importeres som
``from data.downloader import download_and_prepare`` osv.

- **Index cache added**: BM25 indices are now persisted to ``data/indexes`` for faster repeated queries.


Senest opdateret: 02. november 2026.

## Git-integration

En igangværende merge af tre indgående commits fra `origin/bm25` havde én
konflikt i `.gitignore`. Konflikten er løst ved at beholde begge siders regler:
den syntetiske pipelines datasæt/XML og den oprindelige pipelines traces og
PSM-kataloger er alle ignoreret. De indgående ændringer omfatter også
`advanced_rag/` og `requirements.txt`. Den eksisterende lokale commit med
syntetiske data bevares; historikken omskrives ikke.

## 19. november 2026 – separat lokal filtermetrikprototype

Branch `prototype/filter-metrics`, baseret på senest hentede main `e0bde77`.
Nyt selvstændigt modul `eval/filter_audit.py` evaluerer anvendte filtre og
eksplicitte forventede brugerkrav separat. Forventede krav udledes aldrig fra
routeren. Der skelnes mellem match, brud og ukendt metadata, med særskilte
statusser for manglende facit, ingen krav og ugyldige filterargumenter.

Prototypen gemmer tabte/ændrede/ekstra filtre, feltbelæg og valgfri recall mod
kendte snapshot-UID'er. Native source_id erstatter ikke uid. Den understøtter
kilde, lyd, undertekster og maksimal varighed; øvrige felter markeres ukendte.
Der er en offline rapportkommando og fem syntetiske demonstrationscases.

28 nye kontroller består. Hele testsamlingen på denne branch: **161 beståede**.
De tre lokale katalogkontroller gengiver 100 % mod anvendte filtre, men
25,63 % og 0,15 % mod forventede krav for de to tabte undertekstkrav; med
korrekte 3Cat-filtre er begge mål 100 %. Det er puljer før ranking/top-k.
Se `docs/FILTER_AUDIT_PROTOTYPE.md`.

Ingen eksisterende router-, retrieval-, UI-, Jenkins-, Docker- eller modelkode
er ændret. Prototypen er kun lokal, ikke pushet, merget eller udrullet. De
tidligere branches for retry-evaluering, varighedsstop og citationslookup er
ikke indarbejdet i denne branch. Fælles integration afventer review.

## 20. november 2026 – filtermetrik koblet på eksisterende UI

Separat branch `prototype/filter-metrics-ui`, baseret på metrikprototypen og
senest kontrollerede main `e0bde77`. Svarets metrikpanel og Filter-inspektøren
viser nu anvendte filtre med match, brud og ukendt. Brugerkrav står som ikke
evalueret i normale kald, fordi vi ikke har uafhængigt facit. En mærket,
syntetisk demo viser forskellen med facit. Det tidligere ubetingede udsagn
om at alle brugerkrav er opfyldt er fjernet.

Audit gemmes også med den afsluttede execution og vises i historikkens
Analyze-detalje. Metadatafelter til tekstsøgning indgår ikke som hårde krav.
Demoer angiver særskilt, at puljen er citerede replay-programmer; realkald
måler de programmer, der blev givet til svarmodellen.

166 tests består, inklusive fem nye UI/persistens/rendering-kontroller.
JavaScript-syntaks og git diff --check er uden fejl. Demoen er afprøvet i
browser på separat lokal server, uden modelkald. Se docs/FILTER_AUDIT_UI.md.

Branchens normale lokale UI-start virker som hidtil; demoen kræver hverken
databasebygning eller VPN. Ingen merge til main eller fælles udrulning er
foretaget. Router, retrieval og modelopsætning er uændrede.


### Opfølgning: normal UI verificeret og citerede programmer målt separat

Svarets panel måler nu kun de faktisk citerede programmer; Filter-inspektøren
måler fortsat modellens kontekst. Begge audits gemmes med samme execution.
167 tests består. Normal UI uden demo er afprøvet med eksisterende FunctionGemma,
GPT-OSS og BGE-M3 samt et allerede lokalt snapshot med 25 ARD- og 25 3Cat-poster.
Et ARD-spørgsmål gav fem citerede programmer og fem verificerede match på kilde,
tysk lyd og højst 100 minutter (12,7 sekunder). Et tomt søgeresultat gav korrekt
ingen procentværdi. Begge executions er genlæst fra SQLite og kontrolleret.
Dette er ikke en test på hele clusterkataloget. Normal start er fortsat
`python -m ui.server`; demo og rapportkommando er valgfrie hjælpeværktøjer.
Ingen merge til main eller fælles deployment.


### Merge klargjort mod opdateret main

Efter brugerens udtrykkelige ønske om merge er main `246d800` indarbejdet.
Konflikter i execution-felter, UI-inspektør og flowchart er løst med bevarelse
af mains nye Search → Filter-rækkefølge, relevansgrænse, søg-igen-flow og
citationsvisning. Begge filteraudits er bevaret. Hele testsamlingen består nu
med 172 tests; alle tre berørte JavaScript-filer består syntakskontrol.
Git diff --check er uden fejl. UI-modeller og fælles driftsopsætning er ikke
ændret. GitHub-publicering til main følger denne verificerede merge.


## 20. november – FunctionGemma performance, separat evalueringsbranch

Branch `evaluation/functiongemma-performance` fra main `d68f640`. Tilføjer 25
manuelt formulerede dansk/engelske par med facit, samt `--cases`/`--repeats` til
`finetune.evaluate`. Hvert spørgsmål genereres én gang; råt kald og faktisk
produktion efter regler evalueres separat. Routingregler og modeller er uændrede.
Routerens eneste instrumentering er en tidlig kopi af råt og parset output.

Der er detaljer for manglende/ekstra/ændrede strukturerede krav, aliasnormalisering,
parvis korrekthed, gentagelsesstabilitet, fejl, timing og reproduktionsmanifest.
Frie søgeord vurderes særskilt med eksplicitte, kørselbundne vurderinger; høj
embedding-lighed bruges ikke som facit. Eksisterende exact/F1-definitioner bevares.
UI'ets Router-panel viser de nye rapporter og alle spørgsmål med sporing.

Den afsluttende kørsel: 50 unikke spørgsmål, tre gentagelser (150 trials), ingen
kaldfejl og uændret modeldigest. Korrekt værktøj 100 %, helt korrekte strukturerede
krav 66 % råt / 72 % efter regler. Dansk råt 68 %, engelsk råt 64 %; efter regler
72 % for hvert sprog, men ikke samme fejl. Alle 50 normaliserede kald var stabile
over tre gentagelser. Modeltid p50 0,134 s og p95 0,170 s på dette delte miljø.

Foreløbig kvalitativ tekstvurdering er mærket som Codex-vurdering til gruppens
review, ikke uafhængigt menneskeligt facit. Den giver 54 % / 60 % for strukturerede
krav plus vurderede tekster; især tabte dokumentargenrer og årstal i genrefeltet
reducerer scoren. Diagnostiksættet er ikke et certificeret uset benchmark:
ingen præcis overlap med lokal seed-fil efter en rettelse af hilsenen, men den
udrullede models train/val-filer er ikke tilgængelige her.

189 tests består, inkl. 19 nye audit/review/persistens/rendering-kontroller.
JavaScript-syntaks og diff-kontrol består. UI er visuelt afprøvet på separat
lokal server port 8780 med rigtige gemte modelresultater. Ingen merge til main,
modelpublicering eller fælles UI-udrulning. Se docs/FUNCTIONGEMMA_AUDIT.md.


## 20. november – separat rettelse af tabt undertekstkrav

Branch `fix/subtitle-language-routing` bygger på evalueringsbranch `d153e32`.
En afgrænset fælles routingregel genskaber ét tydeligt positivt undertekstsprog
fra dansk/engelsk med/with-tekst, også efter et lydkrav. Andre filtre og query
bevares. Ændringen, belæg og årsag spores i audit og execution-historik.
Modellen og dens rå output er ikke rettet eller trænet om.

228 tests består, heraf 39 nye for rettelsen, bl.a. faktisk BM25-filtrering,
negative/tvetydige udsagn og persistens. Alle 50 spørgsmål er kørt tre gange
mod eksisterende clustermodel med samme digest/prompt/skema/datasæt som før.
Det engelske undertekstkrav bliver nu bevaret i alle tre forsøg; dansk bevares.

Ny rå modelvariation i en engelsk titel betyder, at samlet score fortsat er
72 %. Ved replay af identiske modeloutput isoleres kodeeffekten: gamle output
72 → 74 %, nye output 70 → 72 %, ingen nye forringelser. Den ene times varighed
og hallucinerede ekstra lyd-/titelfiltre er ikke rettet her. Main og fælles
udrulning er uændrede. Se docs/SUBTITLE_ROUTING_FIX.md.


## Varighedsrettelse på separat branch

`fix/duration-language-routing` bygger på undertekstbranch `6155b0b`.
Tydelige inklusive maksimumkrav fortolkes til hele minutter: én time/one hour
bliver 60. Et modelopfundet live-filter fjernes kun, når spørgsmålet har en
sådan varighed og ingen eksplicit programguide-/tids-/kanalindikation.
Lyd, undertekster, udbyder og query bevares. Rettelser gemmes med belæg i trace,
historik og evalueringsrapporter. Strenge grænser, sammensatte eller uklare
varigheder udvides ikke med gættede filtre.

270 tests består, heraf 42 nye. Ny måling: 50 spørgsmål × 3, alle seks en-times
forsøg korrekte. Samme modeldigest/datasæt som forrige kørsel. Struktureret
korrekthed 72 → 76 %, rå model 64 %. Replay på samme tidligere output giver
også 72 → 76 %, ingen regressioner og ændrer kun FG24_da/en. Replay af den nye
kørsels 150 rå output med endelig kode giver præcis de gemte routes. Det oprindelige
manifest bevares; de ekstra grænse-/overflowkontroller fra under inferenskørslen
er dækket af sluttesten og replay med kildehash.
Ingen merge, træning eller fælles udrulning. Se docs/DURATION_ROUTING_FIX.md.
