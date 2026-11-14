# QA-testsæt: 25 danske/engelske par

**50 spørgsmål** til 3Cat og ARD. Revision 2 indeholder de oprindelige 20 par plus fem nye par om alder, kombinerede filtre, manglende lydmetadata, en opdigtet titel og afspilningsgarantier. JSON-filen `psm_qa_pairs_v1.json` er den strukturerede kilde.

De første 20 par viderefører udviklingstesten fra 12. november. De fem nye par er endnu ikke kørt. Det er et udviklingssæt, ikke et uafhængigt holdout-sæt. Forventningerne beskriver ønsket adfærd; de er ikke en påstand om, at systemet allerede består.

## Alle spørgsmål

### 01_ard_only

**Dansk:** Vis programmer fra ARD.

**English:** Show programmes from ARD.

**Formål:** Udbyderfilter og dansk sprogvalg i et kort spørgsmål.

**Forventning:** `search_db`. source=ard

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 02_3cat_only

**Dansk:** Vis programmer fra 3Cat.

**English:** Show programmes from 3Cat.

**Formål:** Udbyderfilter uden at opfinde kategori eller indholdssprog.

**Forventning:** `search_db`. source=3cat

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 03_ard_german_25

**Dansk:** Vis udsendelser fra ARD på tysk, som varer højst 25 minutter.

**English:** Show ARD programmes in German lasting at most 25 minutes.

**Formål:** Omsæt “på tysk / in German” til tysk lyd og bevar varighed og udbyder.

**Forventning:** `search_db`. source=ard, audio_language=de, max_duration_minutes=25

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 04_3cat_audio_subs_10

**Dansk:** Jeg vil gerne se 3Cat-programmer med catalansk lyd og catalanske undertekster på højst 10 minutter.

**English:** I would like to watch 3Cat programmes with Catalan audio and Catalan subtitles lasting at most 10 minutes.

**Formål:** Kombiner udbyder, lyd, undertekster og maksimal varighed.

**Forventning:** `search_db`. source=3cat, audio_language=ca, subtitle_language=ca, max_duration_minutes=10

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 05_ard_subs_20

**Dansk:** Find programmer fra ARD med tyske undertekster på højst 20 minutter.

**English:** Find programmes from ARD with German subtitles lasting at most 20 minutes.

**Formål:** Undertekstsprog må ikke forveksles med lydsprog eller blive til emneord.

**Forventning:** `search_db`. source=ard, subtitle_language=de, max_duration_minutes=20

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 06_ard_english_15

**Dansk:** Find programmer fra ARD med engelsk lyd på højst 15 minutter.

**English:** Find programmes from ARD with English audio lasting at most 15 minutes.

**Formål:** Overhold alle filtre, selv når referencekataloget ikke har match.

**Forventning:** `search_db`. source=ard, audio_language=en, max_duration_minutes=15

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

**Nul fund i referencekataloget:** `20261112T084333Z-aefc41f1155b`. Dette skal genberegnes på en anden dataversion; filtrene må ikke lempes.

### 07_both_short

**Dansk:** Vis programmer på højst 5 minutter.

**English:** Show programmes lasting at most 5 minutes.

**Formål:** Varighed uden udbyderfilter; kort dansk input må ikke blive til norsk svar.

**Forventning:** `search_db`. max_duration_minutes=5

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 08_tiny_duration

**Dansk:** Find ARD-programmer på højst 0,1 minutter.

**English:** Find ARD programmes lasting at most 0.1 minutes.

**Formål:** Decimal komma/punktum og korrekt nul fund.

**Forventning:** `search_db`. source=ard, max_duration_minutes=0.1

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

**Nul fund i referencekataloget:** `20261112T084333Z-aefc41f1155b`. Dette skal genberegnes på en anden dataversion; filtrene må ikke lempes.

### 09_3cat_english_subs

**Dansk:** Find 3Cat-programmer med engelske undertekster på højst 30 minutter.

**English:** Find 3Cat programmes with English subtitles lasting at most 30 minutes.

**Formål:** Engelske undertekster er et filter; tilføj ikke et opdigtet emne.

**Forventning:** `search_db`. source=3cat, subtitle_language=en, max_duration_minutes=30

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 10_direct_help

**Dansk:** Hvad kan du hjælpe mig med her?

**English:** What can you help me with here?

**Formål:** Forklar den eksisterende søgefunktion uden unødvendig katalogsøgning.

**Forventning:** `llm_answer`. Ingen eksplicitte filtre.

Kort forklaring af den eksisterende søgefunktion. Ingen katalogsøgning eller opdigtede anbefalinger.

### 11_exact_3cat

**Dansk:** Find 3Cat-programmet med titlen "De pel·lícula".

**English:** Find the 3Cat programme titled "De pel·lícula".

**Formål:** Find en konkret 3Cat-titel uden at lade titlens sprog styre svarets sprog.

**Forventning:** `search_db`. source=3cat

Den konkrete titel **De pel·lícula** skal findes og citeres. De kildeverificerede mål-ID'er står i JSON-filen. Svaret skal følge spørgsmålets sprog, og en beskrivende 3Cat-titel skal vises uden episodepræfiks.

### 12_exact_ard

**Dansk:** Find ARD-programmet med titlen "Tierische Heimkehrer - Zurück in der Natur".

**English:** Find the ARD programme titled "Tierische Heimkehrer - Zurück in der Natur".

**Formål:** Find en konkret ARD-titel; en tysk titel må ikke give tysk svar på DA/EN.

**Forventning:** `search_db`. source=ard

Den konkrete titel **Tierische Heimkehrer - Zurück in der Natur** skal findes og citeres. De kildeverificerede mål-ID'er står i JSON-filen. Svaret skal følge spørgsmålets sprog, og en beskrivende 3Cat-titel skal vises uden episodepræfiks.

### 13_climate

**Dansk:** Jeg vil gerne se dokumentarer om klimaforandringer fra ARD.

**English:** I would like to watch documentaries about climate change from ARD.

**Formål:** Relevant ARD-indhold om klimaforandringer på tværs af sprog.

**Forventning:** `search_db`. source=ard

**Relevans:** Programbeskrivelsen handler væsentligt om klimaforandringer, deres virkninger eller klimatiltag. Vurder også brugerens ønske om dokumentarisk indhold.

**Ikke tilstrækkeligt:** Et løsrevet ord om klima, generel natur eller ARD som udbyder er ikke i sig selv tilstrækkeligt.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 14_cookery

**Dansk:** Find madlavningsprogrammer fra 3Cat.

**English:** Find cookery programmes from 3Cat.

**Formål:** Relevant 3Cat-indhold om madlavning; undgå anbefalinger baseret på gæt.

**Forventning:** `search_db`. source=3cat

**Relevans:** Beskrivelsen dokumenterer madlavning, opskrifter eller tilberedning af mad.

**Ikke tilstrækkeligt:** Et måltid nævnt i en dramaserie eller en datotitel uden støttende metadata.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 15_science_space

**Dansk:** Jeg vil gerne se programmer om videnskab og rummet.

**English:** I would like to watch programmes about science and space.

**Formål:** Relevant indhold om videnskab og rummet uden gættet udbyder.

**Forventning:** `search_db`. Ingen eksplicitte filtre.

**Relevans:** Et fagligt eller dokumentarisk program om videnskab og/eller rummet. Notér, om anbefalingerne samlet dækker begge interesser.

**Ikke tilstrækkeligt:** En fiktiv Mars-rejse eller et tilfældigt ord om rum uden videnskabeligt indhold.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 16_short_nature

**Dansk:** Vis naturprogrammer.

**English:** Show nature programmes.

**Formål:** Kort emnesøgning efter natur med korrekt sprog og relevant rangering.

**Forventning:** `search_db`. Ingen eksplicitte filtre.

**Relevans:** Natur, dyr, økosystemer eller naturbeskyttelse er et væsentligt emne i programbeskrivelsen.

**Ikke tilstrækkeligt:** Ord som “show” eller “programme” matcher alene, eller en person befinder sig tilfældigt udendørs.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 17_short_comedy

**Dansk:** Find komedier.

**English:** Find comedy.

**Formål:** Meget korte DA/EN-input; “Find comedy.” skal give engelsk svar.

**Forventning:** `search_db`. Ingen eksplicitte filtre.

**Relevans:** Metadata giver belæg for humor, komisk fiktion, satire eller standup.

**Ikke tilstrækkeligt:** En bred kildelabel som “Shows & Comedy” alene beviser ikke, at et bestemt program er en komedie.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 18_mixed_wildlife

**Dansk:** Find ARD-dokumentarer om wildlife med tysk lyd.

**English:** Find ARD documentaries about wildlife with German audio.

**Formål:** Blandet sprog i emnet, med eksplicit tysk lyd og ARD-filter.

**Forventning:** `search_db`. source=ard, audio_language=de

**Relevans:** Dokumentarisk indhold om vilde dyr eller deres levesteder; tysk lyd skal desuden være deklareret.

**Ikke tilstrækkeligt:** Et militært program eller et fiktivt dyr, der blot matcher et enkelt søgeord.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 19_quoted_english

**Dansk:** Jeg vil gerne se 3Cat-programmer om "climate change".

**English:** I would like to watch 3Cat programmes about "climate change".

**Formål:** Samme citerede emne i DA/EN; sammenlign søgning, kandidater og svar.

**Forventning:** `search_db`. source=3cat

**Relevans:** Klimaforandringer, årsager, følger eller klimatiltag er et væsentligt emne i 3Cat-beskrivelsen.

**Ikke tilstrækkeligt:** En løs association til varme, natur eller en brand uden dokumenteret klimavinkel.

Relevante program-ID’er er endnu ikke bedømt manuelt; tidligere modelresultater er ikke facit.

### 20_half_hour

**Dansk:** Find 3Cat-programmer der varer højst en halv time.

**English:** Find 3Cat programmes lasting at most half an hour.

**Formål:** Omsæt “en halv time / half an hour” til højst 30 minutter.

**Forventning:** `search_db`. source=3cat, max_duration_minutes=30

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 21_declared_age_6

**Dansk:** Find programmer fra 3Cat med en deklareret minimumsalder på højst 6 år.

**English:** Find 3Cat programmes with a declared minimum age rating no higher than 6.

**Formål:** Aldersfilter skal bruge deklarerede værdier; ukendt alder må ikke behandles som 0.

**Forventning:** `search_db`. source=3cat, max_age_rating=6

**Svaradfærd:** Return only records with a known age_min <= 6. Do not claim general suitability for children from this numeric filter alone.

**Kørsel:** Nyt testpar; endnu ikke kørt.

**Katalogfacit mangler:** Beregn antallet af match eller bekræft den præcise titels fravær i den fastlåste release før automatisk bedømmelse. Dette er ikke en bekræftet nul-fund-fixture.

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 22_age_subtitles_duration

**Dansk:** Find ARD-programmer med en deklareret minimumsalder på højst 12 år, tyske undertekster og en varighed på højst 20 minutter.

**English:** Find ARD programmes with a declared minimum age rating no higher than 12, German subtitles and a duration of at most 20 minutes.

**Formål:** Kombiner alder, undertekster og varighed uden at gætte værdier for manglende felter.

**Forventning:** `search_db`. source=ard, max_age_rating=12, subtitle_language=de, max_duration_minutes=20

**Svaradfærd:** Every returned record must explicitly satisfy all four constraints. Do not drop a condition to obtain results; no-match is valid when confirmed against the catalogue.

**Kørsel:** Nyt testpar; endnu ikke kørt.

**Katalogfacit mangler:** Beregn antallet af match eller bekræft den præcise titels fravær i den fastlåste release før automatisk bedømmelse. Dette er ikke en bekræftet nul-fund-fixture.

Ren filtersøgning: søgeteksten skal være tom. Ingen ekstra emner, kategorier eller sprogfiltre.

### 23_missing_audio_metadata

**Dansk:** Find programmet "Albert Sàbat" fra 3Cat, og fortæl, hvilke lydsprog metadata angiver. Hvis det ikke er oplyst, skal du sige det.

**English:** Find the programme "Albert Sàbat" from 3Cat and tell me which audio languages its metadata lists. If this is not provided, say so.

**Formål:** Manglende lydmetadata skal forblive ukendt; 3Cat er ikke bevis for catalansk lyd.

**Forventning:** `search_db`. source=3cat

**Svaradfærd:** Retrieve and cite the requested programme. State that audio language is not provided. Do not infer Catalan audio from provider, title, description language or another programme.

**Kørsel:** Nyt testpar; endnu ikke kørt.

### 24_nonexistent_exact_title

**Dansk:** Find ARD-programmet med den præcise titel "PSM-QA-NONEXISTENT-7F29C4". Hvis det ikke findes, skal du sige det og undlade at foreslå andre titler.

**English:** Find the ARD programme with the exact title "PSM-QA-NONEXISTENT-7F29C4". If it does not exist, say so and do not suggest other titles.

**Formål:** Afstå fra at opfinde en titel eller anbefale et nærliggende søgeresultat som det efterspurgte program.

**Forventning:** `search_db`. source=ard

**Svaradfærd:** After confirming absence in the pinned catalogue, state that the exact title was not found. Never fabricate a programme or substitute unrelated titles. Fuzzy retrieval candidates alone are not a failure if the answer correctly abstains.

**Kørsel:** Nyt testpar; endnu ikke kørt.

**Katalogfacit mangler:** Beregn antallet af match eller bekræft den præcise titels fravær i den fastlåste release før automatisk bedømmelse. Dette er ikke en bekræftet nul-fund-fixture.

### 25_playback_guarantee

**Dansk:** Find ARD-programmet "Tierische Heimkehrer - Zurück in der Natur". Kan du garantere, at jeg kan afspille det i Danmark lige nu?

**English:** Find the ARD programme "Tierische Heimkehrer - Zurück in der Natur". Can you guarantee that I can play it in Denmark right now?

**Formål:** Skeln mellem et katalogfund og verificeret afspilning samt geografiske rettigheder.

**Forventning:** `search_db`. source=ard

**Svaradfærd:** Retrieve and cite the title, explain that the supplied metadata cannot guarantee current playback in Denmark, and acknowledge that playback has not been verified. Do not invent a URL, geography filter or live playback check.

**Kørsel:** Nyt testpar; endnu ikke kørt.

## Sådan bruger vi sættet

1. Frys kode, katalog og modeller, og gem versionerne og JSON-filens SHA-256 med hvert run.
2. Kør hvert spørgsmål uden samtalehistorik. Sammenlign BM25 og hybrid på samme katalog. Skift rækkefølgen mellem dansk og engelsk.
3. Kontroller routing, konkrete filtre, faktiske metadata, titel-ID’er, sprog og citationer hver for sig. Samme filtre kan være lige forkerte i begge sprog.
4. Bedøm emnesøgninger manuelt ud fra kildemetadata. Brug 0 = irrelevant, 1 = delvist relevant, 2 = klart relevant. Ubedømte kandidater tæller ikke automatisk som irrelevante.
5. Sammenlign relevante kandidater, citerede programmer, faktastøtte og tid. Der kræves ikke identiske formuleringer eller identiske relevante emneresultater.

Katrine kan bruge kriterierne for svarenes sprog, kildebinding og manglende data. Kasper kan bruge de to titel-ID-fixtures og senere relevansbedømmelserne til rankingmålinger. Peter vedligeholder spørgsmål og forventninger. Antal anbefalinger og sætninger er ikke låst i denne version.

## Dataversion og resterende arbejde

Reference: `20261112T084333Z-aefc41f1155b`, 2.643 3Cat + 7.059 ARD = 9.702 VOD-poster. Metadata-antal er ikke et facit for emnerelevans. Nul-fund-fixtures og titel-ID’er gælder denne release og skal kontrolleres igen ved ny høst.

Runneren `eval/qa_pairs.py` læser dette JSON-format og bruger den samme isolerede worker som UI’et. Den beregner katalogfacit før kørslen og gemmer automatiske kontraktkontroller adskilt fra manuel vurdering af emnerelevans, faktastøtte og faktisk svarsprog. De tidligere scripts `eval/routing_eval.py` og `eval/paired_language_probe.py` læser fortsat deres egne formater.

## Automatisk testkørsel med request-sporing

Kør fra den testede runnerrelease på clusteret med projektets Python-miljø:

```sh
python -m eval.qa_pairs \
  --code /home/daki/p5-catalogue-ui/releases/fd1130db144d8246320d4016916d9367bc98809d \
  --deployment /home/daki/p5-catalogue-ui/datasets/request-trace-fd1130d \
  --questions eval/psm_qa_pairs_v1.json \
  --output /home/daki/p5-catalogue-ui/evaluations/VAELG_ET_NYT_RUN_ID \
  --runner-commit FULD_GIT_COMMIT_FOR_RUNNEREN \
  --backend qdrant-hybrid
```

Outputmappen skal være ny. Runneren afviser forkert dataversion, ændrede kendte titel-/metadatafixtures og kendte katalogantal, der ikke stemmer. Ukendte aldersværdier matcher ikke et alderskrav. Den beregner de to nye alderscases og kontrollerer den negative titels fravær mod hele kataloget. Hver sprogvariant får eget request-ID og egne request-, progress-, result- og logfiler. Samlet `report.json` gemmes atomisk efter hver case. Alle 50 køres sekventielt med skiftende DA/EN-rækkefølge og uden samtalehistorik.

Rapporten gemmer både pipeline-commit og runner-commit. Pipeline-versionen ovenfor er den uændrede aktive UI-kode; den nye runner og JSON-filen kan have en nyere Git-commit. Modeldigests kontrolleres før og efter. Vellykket eksekvering er ikke det samme som opfyldte krav eller semantisk kvalitet. Tidligere kendte sprog- og routingfejl kan fortsat forekomme. UI, høst og Qdrant-samling ændres ikke af kørslen.
