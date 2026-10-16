# Plan og resultater — 16. oktober 2026

## Gennemført plan

1. Kontroller lokal Ollama og start den separate pipelines interaktive script.
2. Definer fem spørgsmål med forventede film-ID'er før LLM-kørslen.
3. Kontroller BM25 og filtre med manuelt angivne søgefelter.
4. Kør LLM → XML-søgefelter → BM25 → anbefalingssvar.
5. Sammenlign med et indeks uden syntetiske film, ret observerede fejl og gentag.

Alle trin er gennemført. Den installerede `qwen3.5:4b` blev brugt med en
grænse på 1.500 outputtokens pr. modelkald. Standardmodellen `ministral-3:3b`
er ikke installeret og er derfor ikke testet. Der blev ikke hentet nye modeller.

## Resultater

| Case | Med syntetiske film | Uden syntetiske film |
|---|---|---|
| Peter og en sauce-robot | 5 relevante film af 5 | Ingen resultater |
| Jonas og håndbold | 5 relevante film af 5 | Ingen resultater |
| Dansk spørgsmål om Kasper og kaffe-kompas | 5 relevante film af 5 | Ingen resultater |
| Titanic med Leonardo DiCaprio og Kate Winslet | Titanic, ID 597 | Titanic, ID 597 |
| Peter med minimumskarakter 4/5 | Ingen resultater, som forventet | Ingen resultater |

Både søgningen uden LLM og den afsluttende LLM-kørsel består 5/5 cases.
I den afsluttende kørsel er alle XML-feltnavne gyldige, og alle krævede
skuespiller-, genre- og ratingfiltre er bevaret. Den samlede registrerede tid
for de fem afsluttende cases var cirka 49 sekunder, eksklusive indlæsning og
opbygning af indeks.

Orchestratoren er også startet fra `/private/tmp`, har vist sin søgeprompt
og er afsluttet med `exit`. Det kontrollerer, at standardstierne virker uden
for projektets rodmappe. BM25- og RAG-originalerne er uændrede.

## Fejl fundet og rettelser

- Modellen brugte først `<actors>`, som parseren ignorerede. Prompten angiver
  nu eksplicit `<actor>` og de tilladte feltnavne; evalueringen kontrollerer
  hele XML-skemaets feltnavne.
- Modellen brugte danske søgeord mod engelske beskrivelser. Prompten kræver
  nu engelske søgeord og genrer, med et generelt dansk oversættelseseksempel.
- Modellen ændrede `Kasper Siebrands` til `Kasper Siebrandt`. Prompten kræver
  præcis navnebevarelse, og parseren kan rette små staveændringer tilbage til
  en næsten identisk frase fra brugerens spørgsmål. Separat kontrolleret med
  den observerede fejl, urelaterede navne, flere skuespillere, korrekte navne
  og ugyldig XML.
- Svarmodellen får nu cast, genrer og rating med i databasekonteksten og bliver
  bedt om højst to korte anbefalinger.

## Filer og gentagelse

- `evaluation_cases.json`: spørgsmål, referencefelter og forventede film-ID'er.
- `evaluation_retrieval.json`: BM25/filtre uden LLM.
- `evaluation_before_fixes.json`: første LLM-kørsel, før rettelser; 4/5
  søgecases bestod, og Peter-casen mistede sit skuespillerfilter.
- `evaluation_results.json`: afsluttende LLM-kørsel med rå XML, faktiske
  søgefelter, søgeresultater, svar, tider og kontrolresultater.
- `evaluate.py`: script til at gentage evalueringen. Kommandoer står i README.

## Hvad testen viser og ikke viser

Testen bekræfter, at de nye film er søgbare gennem hele den separate pipeline,
og at originalfilmen i kontrollen fortsat findes. Baseline bruger samme kode
og samme søgefelter, med syntetiske film fjernet før indeksopbygningen. Der er
ikke kørt en separat LLM for baseline, og resultatet er ikke en bred måling af
anbefalingskvalitet eller generalisering.

Den manuelle læsning af de afsluttende svar fandt anbefalinger med titler og
handlinger fra de returnerede film. Svarene kan stadig have små
formidlingsfejl: det danske spørgsmål blev besvaret på engelsk, et navn blev
forkortet til Jonas Holm i Peter-svaret, og Titanic-svaret nummererede også
oplysningen om, at der ikke var flere resultater. Automatiske beståelser
gælder søgning og søgefelter, ikke fejlfri tekstgenerering.

Et næste evalueringstrin kan være et større, separat testsæt med nye temaer,
omformuleringer og kombinationer af årstal, genrer og personer. De nuværende
spørgsmål er brugt til fejlretning og bør ikke behandles som en uafhængig
slutevaluering.
