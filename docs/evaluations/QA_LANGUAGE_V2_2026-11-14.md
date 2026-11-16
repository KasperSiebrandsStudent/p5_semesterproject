# V2: 25 dansk/engelske spørgsmålpar

Testen blev kørt 14. november 2026 på Worker 2 med GPU-modeller på Worker 3. 50 spørgsmål blev forsøgt: 49 worker-resultater og én teknisk fejl. Samlet køretid ca. 23 minutter. Ingen runtimekode, UI-service eller indeks blev ændret.

- Pipeline: `fd1130db144d8246320d4016916d9367bc98809d`.
- Runner: `eb0440788c6c4d6234cf1129514a0a15db6cb594`.
- Katalog: `20261112T084333Z-aefc41f1155b`, 2.643 3Cat- og 7.059 ARD-poster.
- Backend: `qdrant-hybrid`.
- Modeldigests var uændrede før/efter kørslen.
- Oversættelse af titler/beskrivelser var slået fra. De seks foreslåede ekstra kørsler med oversættelse slået til indgår ikke.

## Fund og begrænsninger

- Dansk “livet i havet” blev fejlagtigt fortolket som live-søgning; engelsk “marine life” blev en emnesøgning.
- Dansk wildlife-request blev omskrevet til `Wilde bad med`.
- Fem færdige kørsler mistede forventet varighedsfilter; det teknisk fejlede spørgsmål manglede også varighed i sin log.
- Tre svar havde forkert eller blandet sprog. 45 havde overvejende forventet sprog, og to havde ingen prosa at bedømme.
- Konkrete kilde-svar-sammenligninger viste fejloversættelser af dyrearter og ingredienser.
- Én kørsel fejlede med `Incomplete PSM context; cannot create citation references`.
- Historiespørgsmålet er tvetydigt, fordi det ikke eksplicit beder om programmer. Dets route-afvigelse er ikke alene bevis for modelfejl.
- Sættet indeholder flere korte tidsgrænser og skelner ikke systematisk mellem klip og hele udsendelser.

24/50 udløste mindst ét automatisk kontrolsignal. Dette er ikke en samlet fejlprocent for sprogforståelse eller relevans. Emnerelevans mangler fortsat manuelt bedømte program-ID'er. Forskellige relevante programmer på dansk og engelsk er ikke automatisk fejl.

## Genskabelse og råresultater

[Spørgsmål og metode](../QA_LANGUAGE_V2.md) · [Frosset JSON-testsæt](../../eval/psm_language_qa_v2.json)

På `daki-worker-2`:

- Spørgsmål: `/home/daki/p5-catalogue-ui/rollouts/psm-language-qa-v2-20261114.json`.
- Rårapport: `/home/daki/p5-catalogue-ui/evaluations/qa-language-v2-20261114/report.json`.
- GPU-observationer: `gpu-observations.jsonl` i samme resultatmappe.

Spørgsmålssættets SHA-256: `3f82c7ffad71b63b50ac98136d40a0972ec9810530b8caa48fb07f43ebf449ed`. Den publicerede JSON er byte-identisk med clusterets testsæt. Katalog, titelfixtures og modelversioner skal kontrolleres igen før en ny kørsel.
