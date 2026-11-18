# Lookup, tracing og evalueringskontroller

Arbejdsgrundlag: main `87c9729`, 18. november 2026. Ændringerne retter citationskontrol og tilføjer kontrolværktøjer; de ændrer ikke routing, søgning eller filtrering.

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


## Integration med main og routerkontrol

Branche `evaluation-main-integration` bygger på main `87c9729`. Det nye dashboard, rankingmetrikker, guidekode og finetune-mappe er bevaret. Gemma-træningskode, datasæt og modelkonfiguration er ikke ændret.

På denne main anvender filterkoden nu lyd- og undertekstfiltre korrekt, når de leveres som strukturerede argumenter. Varighed er endnu ikke i skemaet. De første fund om seks tabte filtre gjaldt den gamle base og må ikke bruges som status for denne version.

Otte routerkald (fire dansk/engelske par) blev kørt via VPN mod den allerede installerede `functiongemma:latest`. Den finjusterede `functiongemma-p5:latest` var ikke installeret ved kontrollen. To kilde-only spørgsmål havde de forventede filtre; seks spørgsmål om lyd, undertekster eller varighed manglede mindst ét forventet filter. Den engelske undertekstforespørgsel blev også delvist fortolket som cast. Dette er en kontrol af den nuværende model og routerens efterbehandling, ikke en vurdering af Katrines kommende model.

Lokal regression: 70 beståede tests og 6 fejl. De seks fejl blev også reproduceret på uændret main `87c9729` og er ikke nye integrationsfejl. Ingen udrulning eller push er foretaget.

## Udvidede fakta- og citationstests

`eval/cases/metadata_facts_v1.json` indeholder 21 eksplicitte faktapåstande
med kendt facit mod fire programfixtures fra dagens fastlåste snapshot. Der
testes korrekt/forkert varighed, lyd og undertekster, tomme felter, ukendte
ID'er og fakta taget fra et andet program. Ukendt belæg holdes adskilt fra
modsigelse. Sproglister sammenlignes uden betydning af rækkefølge; en skalær
sprogkode tester medlemskab af den angivne liste. To modstridende poster med
samme citations-ID giver `unknown/ambiguous_id` i det strukturerede lookup.

```sh
python -m eval.fact_checks --output results/facts-1
python -m pytest tests/test_fact_and_citation_cases.py -q
```

Den første kommando er helt offline og gemmer resultat, kildebelæg og trace.
Facit og metadata er kendt på forhånd; kommandoen udtrækker ikke faktapåstande
fra et frit LLM-svar og siger ikke, at genererede svar generelt er faktatjekket.
Alle 21 kontrolcases bestod: 6 understøttede, 10 modsagte og 5 ukendte.

Citationsbindingen holder nu linjer adskilt. En ledende citation på en ny
linje tilskrives ikke foregående program. Flere citationer efter punktum
knyttes til den samme sætning og markeres som delt tekst. `citation_binding`
i trace/API indeholder tekstsegmenter uden citation og segmenter med flere
kilder. `needs_review` er en markering af rækkevidde, ikke en faktuel dom:
uciteret tekst kan fx være en indledning. Sætningsdelingen er heuristisk;
forkortelser og flere selvstændige påstande i én sætning kan stadig kræve
manuel vurdering.

Den lokale integrationstest bruger den rigtige orchestrator-graf og UI-jobklasse
med styrede søgefund, routing, modelsvar og embedding-vektorer. Den efterprøver,
at route, svar, citationsbinding, native kilde-ID, evidenshash og slutkilder
ender i samme gemte trace, og at dashboardets rankings stadig leveres.
Dette er en integrationstest af kode og sporbarhed, ikke en ny test af LLM- eller
embeddingkvalitet. Den almindelige pipeline beholder `fact_status=not_checked`.
