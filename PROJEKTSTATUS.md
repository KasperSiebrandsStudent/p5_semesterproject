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

## 18. november 2026 – isoleret arbejde med lookup og evaluering

Branche `evaluation-lookup-tracing` fra main `70dc75b`: fælles citationsudtræk,
rettelse af citation efter punktum, eksplicit status ved manglende citationer,
bevarelse af native kilde-ID og automatisk tracefil fra UI-kørsler. Nye
filtermetrikker skelner match, brud og ukendt; strukturerede faktapåstande kan
kontrolleres direkte mod den citerede post. Dette er ikke automatisk
faktaudtræk fra LLM-svar. Se `docs/EVALUATION_LOOKUP_TRACING.md`.

Kontrolgrundlaget er et snapshot fra UI image 38 med 25 poster pr. kilde.
Tolv kontrollerede svar er sammenlignet med rigtige BGE-M3-embeddings.
Semantisk lighed skelner ikke sikkert korrekt og forkert varighed.
Arbejdet er lokalt og ikke udrullet. Ved udrulning skal tracefiler have et
vedvarende volume. Endelig teststatus fremgår af dagens lokale statusfil.

Verifikation: 29 målrettede tests består, inklusive nye lookup/trace-tests og
alle database-loader-tests. Bred kørsel før den sidste provenienstest: 46 beståede,
6 fejl. Samme seks fejl findes på uændret main og vedrører rating/cast samt to
forældede testfixtures; de er ikke rettet i denne afgrænsede branche.


## 18. november 2026 – integration med aktuel main

Aktuel arbejdsbranche er nu `evaluation-main-integration` fra `87c9729`.
En tidligere snæver fetch-konfiguration betød, at den første gennemgang brugte
en forældet main-reference. Main blev derefter hentet eksplicit. Dashboard,
retrievalmetrikker og nye filtre fra gruppen er bevaret ved integrationen.

70 tests består; 6 fejl er reproduceret på uændret aktuel main. På den nye
main virker lyd-/undertekstfiltrering med strukturerede argumenter, men
varighed mangler stadig i skemaet. 8 routerkald mod den installerede,
ikke-finjusterede FunctionGemma viser tabte filtre i 6 cases. Træning, datasæt
og modelkonfiguration er ikke ændret. Den finjusterede model var ikke
installeret ved kontrollen. Se dokumentationen og dagens lokale statusfil.

## 18. november – genkørbar router-/filterpakke

`eval/cases/router_filters_v1.json` gemmer fire dansk/engelske par (otte
spørgsmål) som separat evaluering. `python -m eval.router_filters` kan afspille
captures offline eller teste en allerede installeret model med et fast
metadata-snapshot. Rapporten adskiller model/routing, anvendte argumenter og
filterkode, med schema-mangler og ukendte metadata særskilt.

31 målrettede tests består. Fuld lokal kørsel: 79 beståede og de samme seks
kendte fejl. Den nye live-kommando er kontrolleret mod basemodellen og giver
2/6 understøttede forespørgsler med forventede filtre, plus to særskilte
varighedscases uden schema-understøttelse. Se
`docs/EVALUATION_ROUTER_FILTERS.md` og baseline-rapporten under docs/evaluations.
Gemma-træning, prompts og datasæt er uændret.

Den sidste målrettede kørsel gav 32 beståede tests, inklusive kontrol af at
live-rapporten gemmer modeldigest, prompt-/toolhash og generation settings.
Den brede kørsel på 79 beståede / 6 kendte fejl ligger før denne sidste ekstra
metadata-test. Live- og replay-kommandoerne er verificeret; rapporternes
filhashes fastholder også koden i en endnu ikke committed arbejdskopi.

## 18. november – planlagt udvidelse af fakta og citationer

21 kontrollerede metadata-påstande er gemt i `eval/cases/metadata_facts_v1.json`.
`python -m eval.fact_checks --output <ny mappe>` kører dem offline med trace og
kendte fixtures. Alle 21 består (6 understøttede, 10 modsagte, 5 ukendte).
Sproglisternes rækkefølge giver ikke længere falsk modsigelse, og tvetydige
post-ID'er markeres som ukendte i det strukturerede lookup.

Citationstests fandt og rettede tab af anden citation efter punktum samt
fejlagtig binding over linjeskift. Tvetydige/delte tekstsegmenter eksponeres i
trace/API som `citation_binding`; det er ikke en automatisk faktuel dom.
En lokal integrationstest af rigtig graf og UI-job med styrede model- og
retrievaloutput gemmer hele kæden i samme trace og bevarer dashboard-rankings.
31 målrettede fakta/citations/trace-tests består. Automatisk faktaudtræk fra
LLM-prosa, Gemma-træning, varighedsskema og fælles udrulning er ikke ændret.

Endelig bred kørsel for denne udvidelse: 95 beståede og de samme 6 kendte
fejl fra main. Der er ingen nye testfejl i de tilføjede fakta-, citations-
eller integrationstests.
