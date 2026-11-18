# Router, filtre og sporbarhed – baseline 18. november 2026

Kontrolleret lokalt fra main `87c9729` med vores evalueringsrettelser. Modelkald er foretaget via VPN til den installerede `functiongemma:latest`, uden træning, download eller ændring af fælles drift.

## Hvad viser kontrollen?

Af de seks spørgsmål, som det nuværende skema understøtter, fik **to de forventede filtre**, og fire valgte korrekt søgeværktøj. To yderligere spørgsmål handler om varighed, som mangler i tool-skemaet; de holdes uden for modellens primære score.

Det er en lille kontrol af fire dansk/engelske par. Den er ikke en generel kvalitetsmåling af modellen og siger ikke noget om kvaliteten af Katrines/Kaspers kommende finjusterede model.

| Case | Primært fund | Anvendte filtre | Match / filterbrud / ukendt metadata |
| --- | --- | --- | --- |
| ard_audio_da | Forkert værktøj valgt | ingen | 0 / 0 / 0 |
| ard_audio_en | Forkert værktøj valgt | ingen | 0 / 0 / 0 |
| 3cat_subtitles_da | Manglende eller ekstra routerfiltre | source=3cat | 14 / 3 / 8 |
| 3cat_subtitles_en | Manglende eller ekstra routerfiltre | cast=English subtitles, source=3cat | 0 / 0 / 0 |
| ard_duration_da | Mangler i skemaet | source=ard | 19 / 3 / 3 |
| ard_duration_en | Mangler i skemaet | source=ard | 19 / 3 / 3 |
| 3cat_source_da | Består den afgrænsede filterkontrol | source=3cat | 25 / 0 / 0 |
| 3cat_source_en | Består den afgrænsede filterkontrol | source=3cat | 25 / 0 / 0 |

## Hvor opstår fejlene?

- **Lyd:** ARD-forespørgslerne endte som direkte svar uden databaseopslag. Med korrekte strukturerede argumenter finder filterkoden 22 kendte tyske lydmatch i snapshot’et.
- **Undertekster:** Den danske 3Cat-forespørgsel mistede undertekstfiltret. Den engelske fik også et cast-filter. Med korrekte argumenter finder filterkoden 14 engelske undertekstmatch.
- **Varighed:** `max_duration_minutes` findes ikke i det nuværende skema og bliver tabt før filtreringen. Det er en kontrakt-/implementeringsmangel, ikke blot et spørgsmål om modeltræning.
- **Kilde:** Begge kilde-only spørgsmål gav 25 3Cat-poster uden kendte filterbrud. Søgetekst og efterfølgende rangering er ikke vurderet i dette resultat.

## Sådan kan kontrollen gentages

Spørgsmål og forventninger ligger i `eval/cases/router_filters_v1.json`. `python -m eval.router_filters` kan enten genafspille gemte svar offline eller kalde en allerede installeret model. Kommandoerne og begrænsningerne findes i `docs/EVALUATION_ROUTER_FILTERS.md`.

For sammenligning skal suite, snapshot, kode og indstillinger fastholdes; kun den ønskede modelvariabel bør ændres. Modelnavn/digest og relevante filhashes registreres i rapporten. Den eksisterende router bruger forskellige prompts for base og finjusteret model; denne sammenligning må derfor beskrives som konfigurerede routersystemer, ikke som en isoleret effekt af modelvægte.

Ingen af de otte spørgsmål havde et eksakt tekstmatch i den aktuelle finetune train/val/test-data. Det gør ikke sættet til en bred, uafhængig benchmark. Brug ikke de samme spørgsmål til både træning og endelig evaluering.

## Test og udrulning

31 målrettede tests består. Den fulde lokale kørsel gav 79 beståede og seks fejl; de seks fejl er også reproduceret på uændret main og vedrører rating/cast og to testfixtures.

Branchen er kun lokal. Gemma-træningskode og -data er uændrede. Tracefiler skal have vedvarende lagring før fælles udrulning. Der er ikke automatisk faktatjek af hele LLM-svar; eksplicitte metadatapåstande og semantisk lighed rapporteres særskilt.

## Reference til resultatfiler

- Snapshot SHA-256: `c5a0d14f616d5f71d1473c4c04043c01ba5a8b8249e0caf0b91e6f93ff92a50c`.
- Suite SHA-256: `126f4268ba27d1d2d1c1c26caad1fc09db801dd90f5e9e7cd50fc2635422c081`.
- Modeldigest ved testen: `7c19b650567acfb1bee50d12bb286370e8a54d8877f6a0ecfd01f8c8fdc223bb`.
- Lokale råresultater: `output/fact-check-review-2026-11-18/router-live-final/report.json` i projektets arbejdsmappe.
- Den tidligere fejlgennemgang og resultater fra `70dc75b` er historik; de må ikke bruges som status for nuværende main.
