# Lookup, tracing og evalueringskontroller

Arbejdsgrundlag: main `70dc75b`, 18. november 2026. Ændringerne retter citationskontrol og tilføjer kontrolværktøjer; de ændrer ikke routing, søgning eller filtrering.

- Citationer bruger fælles ID-udtræk. En citation efter punktum kobles til den foregående sætning. En citation uden påstand giver ingen semantikscore.
- `source_id` og `source_uid` bevarer oprindelig identitet ved indlæsning fra databasen. Citations-ID'et er fortsat fx `ARD:18`.
- Semantikkontrollen gemmer påstand og kildebelæg i tracen og bruger også tilgængelig varighed og sprog i evidensteksten. Cosinuslighed er ikke et faktuelt sandhedsresultat. Fler-sætningsafsnit med ét afsluttende citat er fortsat tvetydige: kun den citerede sætning tilskrives posten.
- UI-kørsler gemmer tracefiler med unikt ID i `trace_dir` fra `config/eval.yaml`. API-trin indeholder kontrolresultat og evidens. En fejl under lagring rapporteres; kørselslåsen frigives altid.

## Filtermetrikker

`eval.filters.filter_metrics` måler match, brud på filtre og ukendte felter blandt returnerede poster. Tomme sprogfelter behandles som ukendt, ikke som bevis for fravær. Med en eksplicit liste af forventede native ID'er rapporteres også recall og manglende poster. Tomme resultater har ingen defineret compliance; de godkendes ikke automatisk med 100 %.

`compare_filters` skelner forventede filtre fra faktisk anvendte filtre. Dermed kan tabte filtre holdes adskilt fra fejl i selve eksekveringen. Resultaterne beskriver kendte krav og en kendt kandidatpulje, ikke automatisk generel søgerelevans.

## Faktuelle opslag

`eval.lookup.check_facts` kontrollerer eksplicitte strukturerede påstande som `{uid, field, value}` mod den tilhørende resultatpost. Resultatet er `supported`, `contradicted` eller `unknown`. Værdier og enheder skal være normaliseret på forhånd, fx sekunder for `duration`. Funktionen udtrækker ikke selv fakta fra LLM-prosa og er endnu ikke et automatisk faktatjek af hele brugerens svar. Den almindelige pipeline markerer derfor fortsat `fact_status=not_checked`.

## Genkørsel af kontroller

Et JSON-snapshot skal være en liste af databasepayloads med `audit_point_id`, det oprindelige Qdrant-pointnummer. Kør i Conda p5 med projektets afhængigheder installeret:

```sh
python -m pytest tests/test_evaluation_lookup.py tests/test_semantics.py tests/test_chat_pipeline.py -q
python -m eval.controlled_checks --snapshot records.json --output results --image ebu-chat-ui:38
```

Den anden kommando kalder BGE-M3 på clusterets Ollama via VPN. Den ændrer ikke databasen. Den bruger konstruerede korrekte og forkerte svar om faktiske poster, ikke nye LLM-genererede svar. Den tester filtre uden top-k-begrænsning, så rangering og filtereksekvering kan undersøges særskilt; routermodellen kaldes ikke. Kommandoens modelvært kan ændres med `--host`.

De to udvalgte programmer og deres sprogvarianter er en lille fejlsøgningskontrol, ikke en kalibrering af en universel embedding-tærskel. I kontrolkørslen fik en forkert ARD-varighed højere score end den korrekte; brug direkte metadataopslag til disse fakta.

## Før udrulning

Tracefiler skal ligge på et vedvarende volume, hvis de skal bevares ved containerudskiftning. Den nuværende Docker-udrulning monterer kun database og indekser. Afstem tracevolumet med den ansvarlige for den fælles pipeline, og afklar opbevaring af brugerforespørgsler. Denne branche ændrer ikke Jenkins eller Docker-konfigurationen.
