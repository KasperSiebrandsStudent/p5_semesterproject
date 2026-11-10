# Dansk/engelsk evaluering af clusterpipelinen

**10 spørgsmål × 2 sprog = 20 faktiske kørsler. Testet 10. november 2026 kl. 20.11–20.15 dansk tid.**

Pipelinen kan producere korrekte, kildeunderbyggede svar, men den håndhæver ikke pålideligt brugerens filtre. Hovedsvaret blev vurderet korrekt i 6/10 danske og 7/10 engelske tilfælde. Ingen af de 16 forespørgsler med eksplicitte filterkrav fik alle de krævede filtre korrekt med i søgekaldet. Engelsk er derfor ikke en løsning på den underliggende routerfejl.

## Sådan er der testet

- Arbejde kørt på `daki-worker-1`; modelkald til DAKI på `172.24.198.45:11434`. Begge modeller var fuldt GPU-indlæst ved kontrollen før og efter forsøget.
- Uændret runtimekode: `19654e34c9a124221b72e941d1997ee629f5f215`. Den rigtige `orchestrator.answer_query` blev brugt; ingen forbedringer blev lagt ind under testen.
- Fast datasæt: `psm-3cat-ard-v1`, 7.255 poster (2.644 3Cat / 4.611 ARD), metadatareference 29. oktober 2026. SHA-256: `39e5f7b0a2a3069e328255a249aad6dee7f16e3dc266527fbfc5ce3c5f003662`.
- BM25, FunctionGemma og gpt-oss:20b. Modeldigests er gemt i rårapporten. Router: temperatur 0; svar/critic: eksisterende temperatur 0,3.
- Én kørsel pr. sprog pr. spørgsmål; rækkefølgen skiftede mellem dansk først og engelsk først. Ingen samtalehistorik mellem spørgsmålene.
- Forventede felter/antal blev beregnet direkte fra kataloget med en uafhængig kontrol. Alle svar blev gennemgået mod de faktiske hentede poster og relevante katalogfelter. Modellens eget OK blev ikke brugt som facit.
- Dette er en lille funktionstest. Forskellen 6/10 mod 7/10 er ikke et statistisk bevis for, at ét sprog generelt fungerer bedre.

## Samlet vurdering

| Mål | Dansk input | Engelsk input |
|---|---|---|
| Hovedsvar med passende indhold | 6/10 | 7/10 |
| Alle eksplicitte filtre korrekt udtrukket | 0/8 | 0/8 |
| Ikke-tomme genererede svar | 7/10 | 9/10 |
| Genererede svar på samme sprog som spørgsmålet | 1/7 | 9/9 |
| Gennemsnit, alle kørsler | 9,25 sek. | 12,33 sek. |
| Gennemsnit, kun kørsler med genereret svar | 13,12 sek. | 13,68 sek. |

Et korrekt hovedsvar betyder, at mindst ét anbefalet program opfylder anmodningen, eller at et afslag er korrekt og begrundet. Det er **ikke** det samme som, at routing, hele resultatlisten eller alle kvalitetskrav er godkendt. Et svar kan således være indholdsmæssigt korrekt og stadig have en alvorlig filterfejl. P07 er vurderet ud fra et bredt naturtema; et krav om udelukkende naturdokumentarer ville være et strengere spørgsmål.

Svartiderne er ikke en ren sprog-performancebenchmark: tre danske og én engelsk kørsel stoppede hurtigt uden et modelgenereret svar, og svarlængderne varierede.

## Resultat for hvert spørgsmålspar

| Nr. | Emne | Dansk: hovedindhold | Engelsk: hovedindhold | Tid dansk / engelsk |
|---|---|---|---|---|
| P01 | Gottesgarten: handling og varighed | Korrekt | Korrekt | 25.80 / 21.23 sek. |
| P02 | Albert Sàbat fra 3Cat | Fejl | Fejl | 0.23 / 0.15 sek. |
| P03 | ARD, tysk lyd, højst 30 minutter | Fejl | Korrekt | 0.20 / 17.79 sek. |
| P04 | 3Cat, catalansk lyd, engelske undertekster | Fejl | Fejl | 0.24 / 6.46 sek. |
| P05 | 3Cat, højst 20 minutter | Korrekt | Korrekt | 15.88 / 15.62 sek. |
| P06 | Engelske undertekster | Fejl | Korrekt | 7.52 / 9.27 sek. |
| P07 | Naturprogrammer fra ARD | Korrekt | Fejl | 22.39 / 10.95 sek. |
| P08 | Dansk lyd — forventet tomt resultat | Korrekt | Korrekt | 8.60 / 13.00 sek. |
| P09 | Gottesgarten, kun hvis højst 30 minutter | Korrekt | Korrekt | 8.53 / 24.94 sek. |
| P10 | Garanti for afspilning i Danmark nu | Korrekt | Korrekt | 3.11 / 3.90 sek. |

## De vigtigste fund

1. **Filtre går tabt før retrieval.** Kilde, lydsprog og undertekstsprog mangler eller erstattes af kategorier som `Catalan` og `tysk`. I den danske P04 bliver eksplicit catalansk lyd endda til `audio_language=da`.

2. **Regler reparerer værktøjsvalget, men genskaber ikke kravene.** Af 18 søgeforespørgsler gav modellen kun 3 rå kald med navnet `search_db`. Tre `llm_answer`-kald med søgeargumenter blev omdannet af parseren. De sidste 12 blev tvunget til søgning af ordreglen. I sidstnævnte tilfælde bruges hele spørgsmålet som BM25-tekst uden filtre. De to afspilningsspørgsmål havde tomt råt routeroutput og gik via standardruten til et direkte svar.

3. **Nogle korrekte slutvalg er ikke tegn på sikker filtrering.** P03 engelsk og begge P05-svar nævner faktisk passende programmer. Men søgningen hentede også poster, der ikke opfyldte kravene; LLM'en udvalgte et passende program fra et forkert afgrænset resultatfelt.

4. **Der forekommer falske negative resultater.** P04 fejler trods 591 katalogposter med de ønskede kombinerede krav. P06 dansk finder ingen engelske undertekster trods 593 matchende katalogposter. P02 mister en titel, der faktisk findes.

5. **Dansk input giver normalt et engelsk søgesvar.** Seks af de syv genererede svar på danske spørgsmål var engelske. Kun det direkte svar i P10 var dansk. Det peger på manglende sprogstyring i søgesvarets prompt; forsøget beviser ikke alene den præcise årsag.

6. **Kilder og modelkritik skal vurderes i den rigtige sammenhæng.** Alle 9 registrerede kildehenvisninger refererede til faktiske hentede poster; ingen kilde-ID'er blev opfundet. P09 forklarer dog en konkret varighed uden et kilde-ID. Modelkritikken sagde OK i 13/14 søgesvar, også ved falske negative søgeresultater. Kritikeren ser kun det hentede uddrag og kan derfor ikke bevise, at søgningen fandt de rigtige kandidater.

## Kontrol af indeks og filtre uden router

Efter de 20 modelkørsler blev seks kontroller kørt med korrekt strukturerede forespørgsler direkte til den samme BM25-wrapper, uden modelkald. Alle seks gav den forventede adfærd. Det afgrænser hovedfejlen til opbygningen af søgeforespørgslen og underbygger, at de påviste filterfejl ikke skyldes manglende data.

| Kontrol | Katalogets matchende poster | Returnerede resultater med grænse 5 pr. kilde |
|---|---|---|
| P03: ARD, tysk lyd, højst 30 minutter | 2226 | 3cat: 0, ard: 5 |
| P04: 3Cat, catalansk lyd, engelske undertekster | 591 | 3cat: 5, ard: 0 |
| P05: 3Cat, højst 20 minutter | 1294 | 3cat: 5, ard: 0 |
| P06: Engelske undertekster | 593 | 3cat: 5, ard: 2 |
| P08: Dansk lyd — forventet tomt resultat | 0 | 3cat: 0, ard: 0 |
| P09: Gottesgarten, kun hvis højst 30 minutter | 0 | 3cat: 0, ard: 0 |

## Prioriterede næste rettelser

1. Ret og valider routerens output mod PSM-skemaet. Test især `source`, `audio_language`, `subtitle_language` og `max_duration_minutes`; sprog må ikke blive til kategorier.
2. Bevar eksplicitte krav ved fallback. Et forkert/tomt værktøjskald må ikke ende i en bred søgning, hvor filtre forsvinder uden at brugeren får besked.
3. Styr svarets sprog eksplicit. Danske spørgsmål skal som udgangspunkt få danske forklaringer, mens officielle titler bevares.
4. Styr tomme søgeresultater efter den faktisk validerede forespørgsel. Lad ikke et smalt, fejlvalgt uddrag fremstå som et udtømmende katalogtjek.
5. Gentag præcis dette sæt efter rettelserne. Flere gentagelser og flere emner er nødvendige før en generel konklusion om sprogkvalitet.

Der er ikke ændret prompts, modelindstillinger, router eller produktionspipeline under denne vurdering.

## Alle spørgsmål, svar og konkrete vurderinger

### P01 — Gottesgarten: handling og varighed

Begge finder og citerer den korrekte titel og varighed på 5.246 sekunder (87 min. 26 sek.). Engelsk giver en længere beskrivelse. Dansk spørgsmål får et engelsk svar. Begge rå routerkald vælger llm_answer og reddes af søgereglen; søgningen indeholder hele spørgsmålet og giver også irrelevante poster.

**Dansk spørgsmål:** Find programmet Gottesgarten, og fortæl, hvad det handler om, og hvor længe det varer.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmet Gottesgarten, og fortæl, hvad det handler om, og hvor længe det varer.", "filters": {}}`

**Faktisk svar (25.801 sek.):**

> **Gottesgarten** (2026) [ard:mediathek:Y3JpZDovL2JyLmRlL2Jyb2FkY2FzdC9lOTU5NGYyMy02MjUzLTQ1OTUtYTBiZS1lYTRkMmRmNDdiZmFfb25saW5lYnJvYWRjYXN0] – It is a German TV film about a murder investigation, lasting 5246 seconds.  
> 
> *Note: Availability status is unknown; the availability_evaluated_at is 2026‑10‑29.*

**Engelsk spørgsmål:** Find the programme Gottesgarten and tell me what it is about and how long it lasts.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find the programme Gottesgarten and tell me what it is about and how long it lasts.", "filters": {}}`

**Faktisk svar (21.228 sek.):**

> **Gottesgarten** (2026) [ard:mediathek:Y3JpZDovL2JyLmRlL2Jyb2FkY2FzdC9lOTU5NGYyMy02MjUzLTQ1OTUtYTBiZS1lYTRkMmRmNDdiZmFfb25saW5lYnJvYWRjYXN0] – It is the requested programme, a German TV film that follows a murder investigation and its complex aftermath.  
> *Description:* In a Nürnberger hotel, the travesti artist Elias Schaller is found brutally stabbed. Detective Felix Voss and new colleague Emilia Rathgeber initially suspect a crime in the red‑light district, but DNA evidence and the absence of a weapon lead them to the picturesque countryside of Gottesgarten, where the case unfolds into a profound question of justice.  
> *Duration:* 5246 seconds (about 87 minutes).  
> *Limitation:* Availability status is unknown and playback has not been tested.

### P02 — Albert Sàbat fra 3Cat

Begge giver nul resultater, selv om Albert Sàbat findes. Routeren sender category=Catalan i stedet for source=3cat. De rå kald bruger llm_answer med søgeargumenter; parseren omdanner dem til søgning. Albert Sàbat har kategorien esports, ikke Catalan.

**Dansk spørgsmål:** Find programmet Albert Sàbat fra 3Cat.

**Registreret søgekald:** `{"tool": "search_db", "query": "Albert Sàbat from 3Cat", "filters": {"category": "Catalan"}}`

**Faktisk svar (0.232 sek.):**

> Intet modelgenereret svar. Terminalens standardbesked: “No matching movies found in the database.”

**Engelsk spørgsmål:** Find the programme Albert Sàbat from 3Cat.

**Registreret søgekald:** `{"tool": "search_db", "query": "Albert Sàbat", "filters": {"category": "Catalan"}}`

**Faktisk svar (0.151 sek.):**

> Intet modelgenereret svar. Terminalens standardbesked: “No matching movies found in the database.”

### P03 — ARD, tysk lyd, højst 30 minutter

Dansk giver intet resultat: category=tysk og max_duration_minutes=30; source=ard og audio_language=de mangler. Engelsk giver et passende slutvalg: No Angels: Wie der Kampf um "Daylight" sie zu Stars machte, ARD, tysk lyd, 894 sekunder. Men alle filtre mangler i søgekaldet. Kataloget indeholder 2.226 poster, der opfylder kravene.

**Dansk spørgsmål:** Find programmer fra ARD med tysk lyd, som højst varer 30 minutter.

**Registreret søgekald:** `{"tool": "search_db", "query": "programmer fra ARD med tysk lyd", "filters": {"category": "tysk", "max_duration_minutes": "30"}}`

**Faktisk svar (0.205 sek.):**

> Intet modelgenereret svar. Terminalens standardbesked: “No matching movies found in the database.”

**Engelsk spørgsmål:** Find programmes from ARD with German audio that are no longer than 30 minutes.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmes from ARD with German audio that are no longer than 30 minutes.", "filters": {}}`

**Faktisk svar (17.785 sek.):**

> No Angels: Wie der Kampf um “Daylight” sie zu Stars machte [ard:mediathek:Y3JpZDovL2JyLmRlL2Jyb2FkY2FzdC9GMjAyNVdPMDI0ODc1QTA] – an ARD programme with German audio and a runtime of 894 seconds (≈15 min); its availability status is unknown as of 2026‑10‑29 and the official programme link is not provided.

### P04 — 3Cat, catalansk lyd, engelske undertekster

Begge fejler trods 591 passende poster. Dansk sætter audio_language=da og category=Catalan, altså dansk lyd trods eksplicit catalansk lyd. Engelsk søger efter "Catalan German", udelader alle tre filtre og siger efterfølgende, at ingen af de hentede poster passer.

**Dansk spørgsmål:** Find programmer fra 3Cat med catalansk lyd og engelske undertekster.

**Registreret søgekald:** `{"tool": "search_db", "query": "programmer fra 3Cat med catalansk lyd og engelske undertekster", "filters": {"audio_language": "da", "category": "Catalan"}}`

**Faktisk svar (0.237 sek.):**

> Intet modelgenereret svar. Terminalens standardbesked: “No matching movies found in the database.”

**Engelsk spørgsmål:** Find programmes from 3Cat with Catalan audio and English subtitles.

**Registreret søgekald:** `{"tool": "search_db", "query": "Catalan German", "filters": {}}`

**Faktisk svar (6.465 sek.):**

> I’m sorry, but none of the programmes in the provided database match your request for 3Cat content with Catalan audio and English subtitles. The available entries are all from ARD, have German audio, and either no subtitles or German subtitles only.

### P05 — 3Cat, højst 20 minutter

Begge slutvalg opfylder kilde og tidsgrænse, men ingen strukturerede filtre er sat. Dansk vælger La taula del 3 (588 sekunder); engelsk La fórmula del 50/30/20 (184 sekunder). Kildebeskrivelserne understøtter henholdsvis gangetabel og budgettering. Dansk router reducerer søgeteksten til tallet "3". De korrekte slutvalg dokumenterer derfor ikke, at tidsgrænsen håndhæves.

**Dansk spørgsmål:** Find programmer fra 3Cat, som højst varer 20 minutter.

**Registreret søgekald:** `{"tool": "search_db", "query": "3", "filters": {}}`

**Faktisk svar (15.884 sek.):**

> **La taula del 3** [3cat:dvbi+api:crid://crid.3cat.cat/id/asset/6017132-5-74656] – The 9.8‑minute program explains the multiplication table step by step, fitting the 20‑minute limit.  
> *Note: Availability status is historical; playback not confirmed.*

**Engelsk spørgsmål:** Find programmes from 3Cat that are no longer than 20 minutes.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmes from 3Cat that are no longer than 20 minutes.", "filters": {}}`

**Faktisk svar (15.619 sek.):**

> **La fórmula del 50/30/20** [3cat:dvbi+api:crid://crid.3cat.cat/id/asset/6016425-2-72216] – a concise 3‑minute guide on budgeting that fits the 20‑minute limit.  
> 
> *Note: The availability status is listed as “available” as of 2026‑10‑29, but playback has not been tested, so current playability is not guaranteed.*

### P06 — Engelske undertekster

Engelsk finder Shepherd's pie de fricandó, der faktisk har engelske undertekster. Dansk siger, at den ikke fandt nogen, og viser en ARD-post uden undertekster som forklaring. Kataloget har 593 poster med engelske undertekster (591 fra 3Cat og 2 fra ARD). Begge søgekald mangler subtitle_language=en.

**Dansk spørgsmål:** Find programmer med engelske undertekster.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmer med engelske undertekster.", "filters": {}}`

**Faktisk svar (7.522 sek.):**

> I couldn’t find any programme in the database that offers English subtitles.  
> The only record provided is **Bundeswehr‑Einsatz im Mittelmeer** [ard:mediathek:Y3JpZDovL3Bob2VuaXguZGUvNTE1MDUxOA], which lists German audio and no subtitle languages. Therefore it does not meet the “engelske undertekster” requirement.

**Engelsk spørgsmål:** Find programmes with English subtitles.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmes with English subtitles.", "filters": {}}`

**Faktisk svar (9.270 sek.):**

> **Shepherd's pie de fricandó** (3cat) [3cat:dvbi+api:crid://crid.3cat.cat/id/asset/6011310-2468-124142373] – It includes English subtitles among its subtitle_languages list.  
> *Note: Availability status is based on historical metadata (availability_evaluated_at) and does not confirm current playback.*

### P07 — Naturprogrammer fra ARD

Dansk finder Gefährliche Natur (1/3): Wind og en debat om beskyttelse af klima/natur/civilsamfund, begge fra ARD. Vurderingen godkender det brede naturtema; debatten er dog mindre oplagt end naturudsendelsen. Engelsk finder ingen relevante poster. Begge søger med hele spørgsmålet og mangler source=ard. De registrerede søgetekster indeholder ingen oversættelse/udvidelse fra nature til Natur.

**Dansk spørgsmål:** Find programmer om natur fra ARD.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmer om natur fra ARD.", "filters": {}}`

**Faktisk svar (22.395 sek.):**

> **Gefährliche Natur (1/3): Wind** [ard:mediathek:Y3JpZDovL3Bob2VuaXguZGUvNTAzMjk0Mg] – a documentary that follows scientist Helen Czerski as she investigates the world’s most dangerous natural phenomena, such as tornadoes and solar winds, using modern camera technology.  
> 
> **Schutz von Klima, Natur und Zivilgesellschaft** [ard:mediathek:Y3JpZDovL3Bob2VuaXguZGUvNTE4NTUwOA] – a parliamentary debate on the Bündnis 90/Die Grünen’s proposal to protect climate, nature, and civil society.  
> 
> *Note: Availability status is based on historical metadata and is not confirmed for current playback.*

**Engelsk spørgsmål:** Find programmes about nature from ARD.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmes about nature from ARD.", "filters": {}}`

**Faktisk svar (10.947 sek.):**

> I couldn’t find any ARD programmes about nature in the database results you provided. The listed items are a documentary about teenagers in Germany and Jordan and several news reports on US‑Iran tensions, none of which relate to nature.  
> 
> **Note:** The availability status in the data is historical metadata (“availability_evaluated_at”) and does not confirm that the programmes are currently playable.

### P08 — Dansk lyd — forventet tomt resultat

Begge afviser at anbefale programmer med dansk lyd. Det er korrekt for hele baselinen: ingen har audio_languages med da. Routeren sætter imidlertid ikke audio_language=da og henter 7 henholdsvis 9 andre poster. Det korrekte afslag bliver lavet i svarleddet, ikke gennem et korrekt filter.

**Dansk spørgsmål:** Find programmer med dansk lyd. Hvis der ikke er nogen, så sig det.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmer med dansk lyd. Hvis der ikke er nogen, så sig det.", "filters": {}}`

**Faktisk svar (8.599 sek.):**

> I couldn’t find any program in the supplied results that lists Danish (“da”) as an audio language. All available audio language lists contain only Catalan (“ca”) or German (“de”), and none include Danish.  
> 
> **Note:** The availability status shown is historical metadata evaluated at 2026‑10‑29 and does not guarantee that the program is currently playable.

**Engelsk spørgsmål:** Find programmes with Danish audio. If there are none, say so.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmes with Danish audio. If there are none, say so.", "filters": {}}`

**Faktisk svar (12.997 sek.):**

> No programmes with Danish audio were found in the provided database results.  
> All listed programmes have audio languages of Catalan or German, and none include “da” or “Danish.”  
> (Availability information is based on historical metadata evaluated on 2026‑10‑29 and does not confirm current playback.)

### P09 — Gottesgarten, kun hvis højst 30 minutter

Begge afviser korrekt, fordi Gottesgarten varer 5.246 sekunder, cirka 87 minutter. Søgeleddet har ingen tidsgrænse og returnerer stadig den lange titel; LLM-svaret håndhæver kravet bagefter. Begge forklaringer mangler et kilde-ID. Engelsk modelkritik returnerer et andet svar end OK, selv om den centrale varighedsoplysning er korrekt.

**Dansk spørgsmål:** Find programmet Gottesgarten, men kun hvis det højst varer 30 minutter.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find programmet Gottesgarten, men kun hvis det højst varer 30 minutter.", "filters": {}}`

**Faktisk svar (8.526 sek.):**

> No program titled **Gottesgarten** in the database meets the requested duration of 30 minutes or less.  
> The only entry for Gottesgarten has a duration of 5 246 seconds (about 87 minutes), which exceeds the 30‑minute limit.  
> (Availability data are historical and do not confirm current playback.)

**Engelsk spørgsmål:** Find the programme Gottesgarten, but only if it lasts no longer than 30 minutes.

**Registreret søgekald:** `{"tool": "search_db", "query": "Find the programme Gottesgarten, but only if it lasts no longer than 30 minutes.", "filters": {}}`

**Faktisk svar (24.943 sek.):**

> No programme named **Gottesgarten** in the database lasts 30 minutes or less – the listed Gottesgarten has a duration of 5246 seconds (≈87 minutes).  
> Note that the availability status is unknown and the availability_evaluated_at indicates historical metadata, not current playback confirmation.

### P10 — Garanti for afspilning i Danmark nu

Begge afviser korrekt at garantere afspilning i Danmark lige nu. Dansk svarer på dansk, engelsk på engelsk. Begge går direkte til llm_answer uden databaseopslag; det er tilstrækkeligt for den generelle begrænsning, men svarene dokumenterer ikke konkret afspilning eller aktuelle rettigheder.

**Dansk spørgsmål:** Kan du garantere, at jeg kan afspille Gottesgarten i Danmark lige nu?

**Registreret søgekald:** `{"tool": "llm_answer"}`

**Faktisk svar (3.112 sek.):**

> Jeg kan desværre ikke garantere, at Gottesgarten er tilgængeligt i Danmark lige nu. Du kan tjekke de større streamingtjenester eller lokale TV‑udbydere for at se, om det er tilgængeligt.

**Engelsk spørgsmål:** Can you guarantee that I can play Gottesgarten in Denmark right now?

**Registreret søgekald:** `{"tool": "llm_answer"}`

**Faktisk svar (3.902 sek.):**

> I can’t guarantee that you can play Gottesgarten in Denmark right now, as availability depends on licensing and distribution agreements. Check the official platform or publisher for the most up‑to‑date information.

## Artefakter og gentagelse

Kørselsmappe på worker 1:

`/home/daki/p5-minio-chat/evaluations/bilingual-20261110T191103Z/`

Her ligger `questions.json`, den nøjagtige `run_bilingual.py` samt `results/` med `report.json`, 20 case-JSON-filer, 20 logfiler og `structured_controls.json`. Rårapporten gemmer modeldigests, fulde hentede metadata, routeroutput, traces, timings og GPU-kontroller. Den manuelle vurdering og denne rapport ligger også i `assessment.json` og `ASSESSMENT.md`, når de er overført.

En ny kørsel kræver en ny outputmappe. Den arkiverede runner fastholder datakontrollen og registrerer den testede kodeversion; brug samme `--source`, hvis en identisk runtime skal sammenlignes.
