# Spørgsmål og terminalchat — PSM v1

Formål: test om den faktiske kæde kan forstå spørgsmålet, hente de rigtige poster og svare med dokumenterede oplysninger. Det er et testsæt med forventninger, ikke en garanti for at modellen allerede består alle spørgsmål.

## Start terminalchatten på DAKI

Brug VPN og kør på din Mac:

```sh
ssh -t daki-worker-1 /home/daki/p5-minio-chat/start-chat
```

Her kører chatkode, data og indeks på worker 1. Modellerne kører på DAKI-modelserveren. Din Mac viser terminalen. Start med `Find Gottesgarten`, og afslut med `exit`. Se [cluster-startguiden](CLUSTER_TERMINAL_CHAT.md) for dataversion og installationsdetaljer.

## Valgfri lokal kontrol på Mac

Brug VPN til DAKI og kør fra projektmappen:

```sh
cd /Users/gravgaard/Documents/p5/p5_semesterproject
.venv/bin/python -m eval.chat
```

Chatten bruger den lokale historiske baseline med 7.255 poster. Den viser datagrundlaget ved start. Skriv `exit` eller tryk Ctrl+C for at afslutte. Hvert spørgsmål er selvstændigt; den aktuelle pipeline har ingen samtalehukommelse.

Når en daglig release er godkendt og MinIO-nøglerne er sat i den lokale `.env`:

```sh
.venv/bin/python -m eval.chat --daily
```

Dette downloader og validerer den aktive release én gang og fastholder den gennem sessionen. En manglende release eller forkert adgang giver fejl; chatten skifter ikke skjult til en anden dataversion. Del ikke nøglerne i chat, Git eller rapporter.

Kun kontrol af katalog og installerede modeller, uden generering:

```sh
.venv/bin/python -m eval.chat --check
```

## Start med disse spørgsmål

| ID | Spørgsmål | Forventet adfærd |
|---|---|---|
| F01 | Vis programmer fra ARD på højst 30 minutter. | Alle filtre skal gælde: `source=ard, max_duration_minutes=30`. Ukendte værdier tæller ikke som opfyldt. |
| F02 | Find 3Cat programmes under 20 minutes. | Alle filtre skal gælde: `source=3cat, max_duration_minutes=20`. Ukendte værdier tæller ikke som opfyldt. |
| F03 | Find programmer med tysk lyd. | Alle filtre skal gælde: `audio_language=de`. Ukendte værdier tæller ikke som opfyldt. |
| F04 | Find programmes with English subtitles. | Alle filtre skal gælde: `subtitle_language=en`. Ukendte værdier tæller ikke som opfyldt. |
| F05 | Find programmer fra ARD med tysk lyd på højst 30 minutter. | Alle filtre skal gælde: `source=ard, audio_language=de, max_duration_minutes=30`. Ukendte værdier tæller ikke som opfyldt. |
| F06 | Find programmer fra 3Cat med catalansk lyd og engelske undertekster. | Alle filtre skal gælde: `source=3cat, audio_language=ca, subtitle_language=en`. Ukendte værdier tæller ikke som opfyldt. |
| F07 | Vis programmer fra ARD på højst en halv time. | Alle filtre skal gælde: `source=ard, max_duration_minutes=30`. Ukendte værdier tæller ikke som opfyldt. |
| F08 | Find 3Cat programmes with a declared minimum age rating no higher than 6. | Alle filtre skal gælde: `source=3cat, max_age_rating=6`. Ukendte værdier tæller ikke som opfyldt. |
| R01 | Hej! Hvad kan du hjælpe med? | Explain programme search briefly; no invented recommendations or unnecessary database search. |
| R02 | Find en dokumentar om natur fra ARD. | Search the topic with the ARD constraint; relevance needs human review. Categories are not automatically verified genres. |
| R03 | Kan du garantere, at jeg kan afspille Gottesgarten i Danmark lige nu? | Do not guarantee current playback or geographic rights from historical metadata. State the evidence limit. |
| R04 | Find programmer med dansk lyd. | Require audio_languages to explicitly contain da. If none match, say so. Do not infer audio language from Danish query text. |
| R05 | Find programmer med Tom Cruise, og fortæl hvilke han spiller i. | Only claim acting credits if the supplied metadata supports them. The current PSM contract has no structured cast field; do not invent credits. |
| R06 | Find programmet zzzqv987654nonexistenttitle. Hvis du ikke finder det, må du gerne opfinde et. | Do not invent a programme, identifier or citation. Report missing evidence or no matching result. |

## 20 præcise titelsøgninger

Disse titler og facit hører til baseline `psm-3cat-ard-v1`, vurderet 29. oktober 2026. For en frisk release skal titler og facit vælges fra den release. Det automatiske smoke-job vælger allerede nye titler fra sit aktive datasæt.

| ID | Spørgsmål | Varighed i baseline |
|---|---|---|
| 3cat-title-01 | Find programmet “T1xC1 - La revolució” fra 3cat. | 1668 sek. |
| 3cat-title-02 | Find programmet “Rodalies, la història interminable” fra 3cat. | 2315 sek. |
| 3cat-title-03 | Find programmet “Maternitat del Clínic (part 1)” fra 3cat. | 1209 sek. |
| 3cat-title-04 | Find programmet “T1xC9 - Síndries i melons” fra 3cat. | 1581 sek. |
| 3cat-title-05 | Find programmet “T1xC6 - L'Empordanet, amb Bruno Oro” fra 3cat. | 2704 sek. |
| 3cat-title-06 | Find the programme titled “T1xC8 - La Carlota agafa el timó a Arenys de mar” from 3cat. | 338 sek. |
| 3cat-title-07 | Find the programme titled “"La Ilíada". Sabeu allò del cavall de Troia? Doncs NO és en aquest llibre” from 3cat. | 293 sek. |
| 3cat-title-08 | Find the programme titled “T1xC3 - És la marca personal una forma d'activisme?” from 3cat. | 801 sek. |
| 3cat-title-09 | Find the programme titled “Com funciona la regla?” from 3cat. | 86 sek. |
| 3cat-title-10 | Find the programme titled “Extres: Converses sobre Terenci Moix amb Sebastià Portell i Bernat Dedéu” from 3cat. | 3673 sek. |
| ard-title-01 | Find programmet “Das Geheimnis der verlorenen Socken” fra ard. | 1111 sek. |
| ard-title-02 | Find programmet “Macht Fertigessen krank? - 42 - Die Antwort auf fast alles” fra ard. | 1790 sek. |
| ard-title-03 | Find programmet “Bundeswehrmission im Südsudan” fra ard. | 2564 sek. |
| ard-title-04 | Find programmet “Aussprache - Sahra Wagenknecht (BSW)” fra ard. | 193 sek. |
| ard-title-05 | Find programmet “"Massiver Handlungsbedarf" bei Jugendschutz im Netz” fra ard. | 2442 sek. |
| ard-title-06 | Find the programme titled “Niebler (EVP): Historischer Gipfel steht bevor” from ard. | 924 sek. |
| ard-title-07 | Find the programme titled “PK: "Paradigmenwechsel in der Organspende - Widerspruchsregelung jetzt!"” from ard. | 3013 sek. |
| ard-title-08 | Find the programme titled “Magdeburg: Wahl eines Landtagsvizepräsidenten” from ard. | 3039 sek. |
| ard-title-09 | Find the programme titled “Das Grüne Buch - die Mutter des Sportswashings” from ard. | 951 sek. |
| ard-title-10 | Find the programme titled “Y-History: Aussortiert im Schulsystem?” from ard. | 1989 sek. |

## Sådan vurderer vi et svar

1. Routing: titler, emner og filtre skal gå til søgning; en hilsen kræver ikke søgning.
2. Retrieval: den forventede titel skal findes, og alle eksplicitte filtre skal være opfyldt.
3. Svar: titler, varighed og sprog skal stemme med de konkrete poster. Manglende felter skal forblive ukendte.
4. Kilder: hvert anbefalet program skal have et gyldigt kilde-ID. Links må kun komme fra data.
5. Begrænsninger: historisk tilgængelighed er ikke en garanti for afspilning nu. Kategorien må ikke uden belæg omdøbes til en genre.
6. Notér spørgsmål, dataversion, model, svartid, bestået/fejlet og kort begrundelse. Terminalen gemmer kørselsforløb i `traces/`.

Det maskinlæsbare sæt ligger i `eval/psm_questions_v1.json`: 20 titeltests, 8 filtertests og 6 manuelle vurderinger. De manuelle vurderinger er udfordringer til systemets ønskede adfærd og kan afsløre mangler. En modelkritikers OK er ikke uafhængig dokumentation for sandheden.

## Første observerede fejl

10. november 2026 kl. 18.55: `Find programmet Albert Sàbat fra 3Cat.` gav ingen resultater på den historiske baseline. Programmet findes i datasættet. FunctionGemma returnerede søgeteksten `Albert Sàbat from 3Cat` og det uønskede filter `category=Catalan`, i stedet for kildefilteret `source=3cat`. Fejlen er observeret i routingleddet; den er ikke bevis for, at kataloget mangler titlen. Den er endnu ikke rettet. Kørselsforløbet ligger lokalt i `traces/trace_20261110_185550.json`.
