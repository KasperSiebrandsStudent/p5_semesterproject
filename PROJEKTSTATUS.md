# Fælles projektstatus

Senest opdateret: 24. november 2026.

## Godkendt udrulning: kun årstal og episodekoder — 24. november 2026

Branchen `fix/catalogue-title-year` er baseret på nyeste main `005618f` og
indeholder kun de to bruger-godkendte rettelser fra den lokale prototype:
formatteringen tilføjer ikke `(?)` ved ukendt år, og rene 3Cat-episodekoder
vises som en lokaliseret markering for manglende titel. Kildeoplyste navne
efter en kode bevares. Originale titler og andre metadata ændres ikke i lageret.

Kategorioversættelsen fra `fix/catalogue-presentation` er udskilt: ingen
kategoritabel, ændring af genre-kontekst eller nye kategorifelter i API'et er
med. Modelvalg, retrieval, ranking, database og Jenkins-konfiguration er uændrede.

140 relevante Python-tests og 50 JavaScript-tests består. En regressionstest
bekræfter også, at genren `cuines` fortsat gives videre som før. Brugeren har
godkendt push/merge og udrulning af disse to ændringer. Kørende image og nye
resultater verificeres efter Jenkins. Se `docs/CATALOGUE_TITLE_YEAR.md`.

## Svarsprog ved fremmedsprogede kilder — 24. november 2026

På `fix/answer-language-context` fra main `40fc927` er en bekræftet fejl med
`gemma4:e4b` undersøgt. Live-job `bf04ebd4d1634a23ad219bf6d656d383` havde
`response_language=da`, men svaret var hovedsageligt tysk med dansk
resultatoverskrift. Sprogvalget var altså nået frem; det var ikke en demo eller
et tabt dropdown-valg.

Rettelsen tilføjer en instruktion på det valgte sprog først i systemprompten
og sidst i den aktuelle brugermeddelelse, efter katalogtekst og eventuel
historikopsummering. Den gælder katalogsvar, direkte svar og lokalisering af
kodens standardsvar. Modeloperationen registrerer nu også `response_language`.
Originalt spørgsmål, søgefiltre, kildetekst og gemt historik ændres ikke. Der
indføres ingen ekstra modelkald, sprogdetektor, modeludskiftning eller
UI-/databaseændring. Kald uden eksplicit sprog beholder tidligere payload.

125 relevante Python-tests består, herunder tests af den faktiske
Ollama-payload for da/en/de med tyske kilder og tidligere tyske svar.
Kontrollerede kald mod den eksisterende model med samme fem programkort:
begge baselinekald gav overvejende tysk ved dansk valg; de ni rettede prøver
fulgte overordnet det valgte sprog, også ved sprogskift og fremmedsproget
historik. Alle ni beholdt samme sæt af fem kilde-ID'er. Det er en afgrænset
sprogprøve, ikke et kvalitetsbenchmark eller garanti for fejlfri oversættelse.
Der ses stadig fx “Spielfilm”/“spiefilm” i enkelte danske svar, spørgsmålstegn
ved ukendte år og usikre tilgængelighedspåstande. Disse begrænsninger er noteret
uden at erklære dem løst.

Separat fund: den konkrete Dream Scenario-forespørgsel blev routet som
`description`, ikke titelopslag. Det forklarer, at andre programmer kommer med;
den rettelse kræver særskilt routingarbejde og er ikke del af sprogændringen.

Brugeren har godkendt udrulning. Rettelsen pusher og merger til main via
Jenkins; den aktuelle container og et nyt dansk Dream Scenario-svar kontrolleres
efter udrulning. Se `docs/ANSWER_LANGUAGE_CONTEXT.md`.

## Demo-/filtersprog — 24. november 2026

På separat branch `fix/ui-recording-language` fra nyeste main `5f3afe1` er en
manglende oversættelse af strukturerede filtermærker rettet. Programkort,
filteroversigt, lokale forklaringer og inspector bruger samme præsentation af
`field`/`value`. Fx vises `live=20:00` som “sendes kl. 20:00” eller “auf Sendung
um 20:00”. Facit, operatorer, metadata og gemte engelske `wanted`-tekster ændres
ikke. Dansk undertekstlabel er rettet til “Undertekster på …”.

Skærmbilledets engelske svar stammer fra lokal demo på port 8773, som afspiller
20. november-optagelsen. Hvert demosvar forklarer nu, at svarets oprindelige
sprog bevares og sendetider er historiske. Der foretages ingen skjult
oversættelse eller ny faktapåstand om optagelsen. Live-UI på worker2 har
`demo=false`; samme engelske ARD-spørgsmål med `response_language=da` gav et nyt
dansk svar på 5,11 sekunder med 24. november-sendefelter. Dette var en
sprogkontrol, ikke en godkendelse af alle svarets faktuelle formuleringer.

49 JavaScript-tests og 20 Python-tests består. Browserkontrol af samme
optagelse bekræfter danske og tyske filtermærker samt demosvarsbeskeden.
Udrulning er godkendt. Nyeste main `f4bc077` er integreret, inklusive
rundvisning og 3sat/KiKA. Den nye rundvisningsknap har fået dansk/tysk label;
rundvisningens indhold er bevaret fra main. Jenkins build 118 er i gang med
en separat høst; den afbrydes ikke. Deploy-resultatet verificeres efter push.
Ingen cluster-, database-,
model- eller pipelinekonfiguration er ændret af rettelsen; Kaspers nyeste
main-ændringer, inklusive modelvalg, er bevaret.

## Samlet UI- og ZDF-integration — 24. november 2026

På `ui/three-language-menu` er Kaspers `main` til og med `1ec1822`
(`9f898dc`: ZDF/metadata og `1ec1822`: hele kataloget) integreret med vores
UI-oversættelser. Konflikten i `app.js` er løst, så ZDF, tilgængelig-fra,
underteksttilstedeværelse med ukendt sprog og cachet input er bevaret sammen
med dansk/engelsk/tysk visning. Cachede tokens tælles ikke dobbelt, og
output-only tokenrapporter vises stadig. Databasen genopbygges ikke af denne
ændring; `config/psm.yaml` beholder `limit: null` fra main.

Verifikation af kombinationen: 127 Python-tests og 44 JavaScript-tests består,
inklusive ZDF/mapping, tilgængelighed, tokenregnskab, finetune-datasæt,
chat/API og oversatte UI-visninger. `git diff --check` består. Den allerede
færdige fulde høst er bekræftet i Jenkins build 112 med SUCCESS. Push/merge
er godkendt af brugeren; udrulning verificeres særskilt efter main-push.

## UI og svar på tre sprog — 24. november 2026

Separat branch `ui/three-language-menu` fra main `c88e1ea`. Dansk, engelsk og
tysk deler nu ét sprogvalg for chatmenuer og nye modelsvar. Automatisk valg følger
IP-land, derefter et understøttet browsersprog og til sidst engelsk. Manuelt valg
gemmes og har førsteprioritet. Afspilningsland og lyd-/undertekstfiltre er fortsat
uafhængige af UI-sproget. ECHO/EBU-branding i topbaren bevares; knappen
Overall results og dialogoverskriften oversættes. Ingen CSS-/farveændring.
Pipelinepanelets overskrift, introduktion, knapper, seks trin, forklaringer,
status og flowdiagram oversættes nu også. Samlede resultater har nu også
oversatte faner, bedømmelsesvalg, gemmeknapper, metrikforklaringer, kørsler og
routervisning. Feltnavne i tekniske tabeller oversættes; rå data bevares.
Visningen opdateres ved sprogskift,
både før og under/efter et spørgsmål; rå trace-nøgler og inputdata bevares.

Fast UI-tekst og lokale opfølgningssvar oversættes uden modelkald. Originale
programtitler, kildemetadata, URL'er, citation-ID'er og tidligere modelsvar
bevares. UI/API understøtter nu kun da/en/de. Gamle gemte sprogvalg uden for disse
ignoreres. Dokumentation: `docs/REPLY_LANGUAGE.md`.

Seneste sprogkontrol: 39 Python-tests og 41 JavaScript-tests. Browserkontrol af alle tre
sprog, gemt valg, Enter, programhandlinger og lokale forklaringer. Tre reelle
korte direkte svar gennem graphen på clusterets eksisterende gpt-oss-model gav
dansk/engelsk/tysk. Første IP-kontrol brugte fallback; ved den sidste kontrol
svarede det faktiske opslag med dansk standardvalg for IP-land Danmark.
Dashboard er kontrolleret med lokale testdata i hukommelsen: bedømmelse og valgt
BGE-M3-fane bevares under sprogskift, og testgemning virker. Ingen fælles
bedømmelser er skrevet. Cache/genoptegning bevarer også igangværende gemning,
valgt kørsel og model; gemte ID'er og numeriske værdier er uændrede.
Ingen routing-, database-, model-,
Jenkins- eller clusterkonfiguration ændret. Ikke udrullet til fælles UI.

Efter sprogreview er de oprindelige 577 danske/tyske tekstpar gennemgået, bl.a.
Messi-eksemplet, ordrette formuleringer og ental/flertal. De udfoldede tekniske
detaljer oversætter nu også de registrerede trin- og handlingsnavne. Rå engelske
nøgler og programdata bevares. Nye kontroller dækker alle backend-trin og faste
UI-nøgler, tekstparametre og markup. Den lokale UI på port 8773 viser rettelserne
efter genindlæsning. Kaspers efterfølgende main-ændringer er siden integreret; se statusafsnittet øverst.

## Benchmark-målinger — 23. november 2026

På separat branch `fix/benchmark-scoring` fra main `ff21c71` er to målefejl
rettet i `eval/benchmark/scores.py`. Numeriske filtre bevarer deres operator,
så `>3` og `<3` ikke tæller som et match. Ens decimaltal kan stadig matche på
tværs af formatering. Titelfacit får højst point én gang; gentagelser optager
stadig deres placering uden ekstra gain. Recall, viste titler og manglende
titler bruger samme tildeling, også ved overlappende titellabels.

De oprindelige fejl er reproduceret før rettelsen. Efter: 64 relevante tests
består, inklusive 1.024 kombinationer med gentagelser/overlap/cutoffs. Kontrollen
med `rating >3` mod `<3` går fra 100 % til 0 % filtermatch; serieeksemplets nDCG
går fra 1,63093 til 1,0. Metrikkens titellabel-politik og begrænsninger er
beskrevet i `eval/benchmark/README.md`. Tidligere resultatfiler er ikke omskrevet.

Ændringen er isoleret til evaluering, tests og dokumentation. Ingen ændring af
routing, søgning, UI, modeller, Jenkins eller databasen. Endnu ikke merget til
main eller udrullet.

## UI-svarsprog — 23. november 2026

Separat branch `ui/ip-answer-language` fra main `d1b5311` indeholder automatisk
svarsprog ud fra det eksisterende IP-landeopslag og dropdown til manuelt valg.
Valget følger API, graph-state og svarmodellen særskilt fra katalogets
lyd/undertekstfiltre. 14 sprog, gemt browservalg og reservevalg fra browsersprog.
72 relevante Python-tests og 7 JavaScript-tests består. Reelle LLM-kald bekræfter
dansk/engelsk svarvalg og oversatte svaroverskrifter. Visuel kontrol bruger mock
DK, da ipwho.is aktuelt giver HTTP 429; fallback er dokumenteret.
Svarsprog er udrullet i Jenkins build 99. Den efterfølgende layoutændring flytter
“Reply language” nederst i venstre sidebar ved landevalget. De to dropdowns er
samlet i én kompakt blok med én fælles hjælpetekst.
Se `docs/REPLY_LANGUAGE.md`.

## Katalogbaseret evaluering — 23. november 2026

På separat branch `evaluation/catalogue-100-bilingual`, baseret på main
`67c2f94`, ligger nu 100 spørgsmål (50 dansk-engelske par) med 25 dokumenterede
ARD-film og 25 3Cat-programmer. JSON-facit og kompatibel benchmark-CSV ligger i
`eval/cases/catalogue_bilingual_100_v1.*`. Rene kontrolfunktioner, forklaring og
første kørselsrapport ligger i `eval/catalogue_metrics/`.

100 FunctionGemma-kald gennemført mod clusteret. Read-only BM25-genafspilning
på worker2 mod 6.847 poster: kendt mål i top 5 ved 15/50 danske og 18/50 engelske
spørgsmål. Alle 50 mål er verificeret; der er ikke kørt hybrid eller genereret
LLM-svar. Emnebevarelse afventer manuel vurdering. Egne tests + den nye
benchmarklæser består med 22 tests. Ti allerede eksisterende schema/rating/merge-
fejl blev reproduceret på ren main-baseline og er ikke ændret her. Se rapporten
`eval/catalogue_metrics/reports/2026-11-23.md` for scope og konkrete fund.

Denne branch ændrer ikke fælles routing, UI, database, modeller eller Jenkins.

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
