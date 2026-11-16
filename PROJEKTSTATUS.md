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


## 13. november 2026 — genbrugelige QA-spørgsmål

Tilføjet `eval/psm_qa_pairs_v1.json` og læseversionen `docs/QA_TEST_PAIRS_V1.md`: 20 dansk/engelske regressionstestpar, 40 spørgsmål. Sættet bevarer spørgsmål fra 12. november og angiver forventet route, filtre, sprog, to kendte titel-ID’er og to katalogafhængige nul-fund-cases. Syv emnepar har relevanskriterier, men mangler manuelt bedømte program-ID’er. Tidligere modelbesvarelser er ikke facit.

JSON-struktur, unikke ID’er/spørgsmål, numeriske filtre, antal cases og de to titel-ID’er er kontrolleret; titel-ID’er stemmer med den separate metadataeksport. De to kopier af JSON-filen er byte-identiske. Reference er `20261112T084333Z-aefc41f1155b`; en ny høst kræver nye katalogkontroller. Der er ikke ændret runtime, UI eller Jenkins, og der er ikke kørt modeller. En runner til det nye format og de manuelle relevansbedømmelser er næste skridt.

### Udvidelse samme dag: 25 par

QA-sættet er udvidet til 25 par / 50 spørgsmål (revision 2). De første 20 par er uændrede. Fem nye, endnu ikke kørte par dækker to aldersfiltercases, manglende lydmetadata for Albert Sàbat, en opdigtet præcis titel og manglende garanti for aktuel afspilning i Danmark. Antal katalogmatch for aldersfiltrene og den opdigtede titels fravær er eksplicit markeret som uverificeret. JSON, unikke spørgsmål og bevarelse af de oprindelige par er kontrolleret. Ingen modelkørsler eller runtimeændringer.

## 14. november 2026 — push og 50-spørgsmåls testkørsel

25-pars JSON-sættet og læsedokumentationen gøres klar til push på ui-prototype sammen med `eval/qa_pairs.py`. Runneren tester den aktive UI-worker på en fast kode-/katalogrelease, gemmer request-spor, svar, tider, modeldigests og særskilte automatiske/manuelle kontroller. Ubedømte emnecases bliver ikke automatisk semantisk bestået. Nye katalogoracles beregnes for alder og negativ titel før modelkørsler. Testen køres isoleret uden ændring af UI-service, daglig pipeline eller publiceringspointere. Resultatstatus føjes til en separat kørselsrapport efter afslutning.


## 16. november 2026 — publicering af sprogtest V2

Tilføjet `eval/psm_language_qa_v2.json`, 25 dansk/engelske par (50 spørgsmål), samt `docs/QA_LANGUAGE_V2.md` og `docs/evaluations/QA_LANGUAGE_V2_2026-11-14.md`. Fokus er forståelse, søgeomskrivning og sprog; alder, geo og afspilningsgarantier bedømmes ikke. JSON er byte-identisk med clusterets testinput fra 14. november, verificeret med rapportens SHA-256. Validering mod eksisterende runner og kontrol af antal, unikke ID'er og bevarede spørgsmålspar er bestået.

Den allerede afsluttede clusterkørsel forsøgte 50 spørgsmål med pipeline `fd1130d`: 49 worker-resultater, én teknisk kontekstfejl. Kendte forståelses-, filter- og oversættelsesfejl er beskrevet i resultatoversigten. Ingen ny modelkørsel, runtimeændring eller deployment indgår i denne publicering. V1 bevares. Manuelle relevanslabels mangler fortsat; der er ingen samlet semantisk beståelsesprocent.
