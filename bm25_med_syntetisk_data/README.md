# BM25 med syntetisk data

Separat pipeline med egne scripts, originale CSV-filer i den fælles `dataset/` i projektroden,
1.000 syntetiske film i `syntetisk_data/` og eget `movies_dvb-i.xml`.
Pipelinen læser og skriver ikke i `bm25/` eller `rag_experiment/`.
Den bruger samme lokale Ollama-model som den oprindelige pipeline.

Fra projektets rodmappe:

```sh
conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/transform_to_dvbi.py
conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/orchestrator.py
```

Første kommando bygger kataloget. Anden kommando starter den interaktive søgning.
Pipelinen kan også køres fra roden med `python orchestrator.py bm25_syntetisk`.
Kør første kommando igen efter ændringer i CSV-filerne, og genstart søgningen.
Begge scripts bruger som standard stier relativt til denne mappe, uanset hvorfra
kommandoen køres.

Standardmodellen er `ministral-3:3b`. Vælg en anden installeret Ollama-model med
`OLLAMA_MODEL`. Eksempel med den lokalt installerede `qwen3.5:4b`:

```sh
OLLAMA_MODEL=qwen3.5:4b conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/orchestrator.py
```

## Lille evaluering

`evaluation_cases.json` indeholder fem på forhånd definerede cases: Peter/sauce,
Jonas/håndbold, et dansk spørgsmål om Kasper/kompas, Titanic fra originaldata og
en søgning med minimumskarakter, der skal give nul resultater.

```sh
# Test søgning og filtre med manuelt angivne søgefelter, uden LLM.
conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/evaluate.py --retrieval-only --output bm25_med_syntetisk_data/evaluation_retrieval.json

# Test LLM → XML-søgefelter → BM25 → LLM-svar.
OLLAMA_MODEL=qwen3.5:4b OLLAMA_NUM_PREDICT=1500 conda run --no-capture-output -n p5 python bm25_med_syntetisk_data/evaluate.py
```

Resultater gemmes løbende i JSON, inklusive søgefelter, film-ID'er og LLM-svar.
Der sammenlignes med et nyt indeks bygget fra samme katalog uden de syntetiske
film. Begge indeks modtager samme søgefelter; den oprindelige pipeline køres og
ændres ikke. Modellen genererer kun svar til kataloget med syntetiske data.

En positiv case består, hvis mindst én af de fem returnerede film er i dens
forventede ID-liste. En negativ case består kun ved nul resultater.
Evalueringen kontrollerer også, at XML-feltnavnene er gyldige og de krævede
skuespiller-, genre- og ratingfiltre er bevaret (`checks_passed`).
`precision_at_5` er antal relevante hits divideret med fem, også når færre end
fem film returneres. LLM-svar skal desuden læses manuelt; en bestået søgning
beviser ikke, at svaret er korrekt. Dette lille testsæt er en funktionskontrol,
ikke en bred måling af anbefalingskvalitet.

Søgeprompten beder om engelske søgeord og uændrede personnavne. Hvis modellen
laver en lille staveændring i et skuespillernavn, sammenligner parseren med
fraser med samme antal ord i brugerens spørgsmål. Kun et match med mindst
0,9 tegnlighed erstatter modelnavnet. Det er ikke generel navnegenkendelse og
retter ikke stavefejl, som brugeren selv har skrevet. Den rå XML og de faktisk
brugte felter gemmes begge i evalueringsresultatet.

`import_data.py` indlæser originaldata og tilføjer de syntetiske rækker i
hukommelsen. Det ændrer ikke CSV-filerne. `links_small_append.csv` føjes til
den indlæste `links.csv`, da kolonnerne er ens. ID-kollisioner og ufuldstændige
syntetiske relationer afvises. Gentagne kørsler tilføjer ikke dubletter.

`transform_to_dvbi.py` bruger den fælles indlæsning i denne pipelines
`import_data.py`, fletter tabellerne og skriver XML. `bm25.py` opbygger herefter
indekset i hukommelsen, når `orchestrator.py` starter.

De syntetiske film har ingen ratings eller instruktørkrediteringer. Et filter på
minimumskarakter eller instruktør vil derfor udelukke dem. Der opfindes ingen
ratings. Pakken beskrives nærmere i `syntetisk_data/README.md`.

Med de nuværende filer forventes 46.433 unikke film-ID'er og 46.430 søgbare film;
tre originale poster mangler titel og springes over ved XML-konverteringen.

Originaldata og genereret XML er gitignored. Originaldata ligger i den fælles
`dataset/` i projektroden, som alle eksperimenter bruger. På en ny checkout kan de fem originale
CSV-filer kopieres ind igen, eller `import_data.py` kan hente Kaggle-datasættet,
hvis det mangler. De syntetiske append-filer ligger separat og kan følge koden.
