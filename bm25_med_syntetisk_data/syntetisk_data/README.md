# 1.000 fiktive DAKI-film: tilføjelsesfiler

Pakken indeholder KUN nye rækker, ikke kopier af de oprindelige data.

## Hvad skal sættes sammen?

| Ny fil | Føjes til |
|---|---|
| movies_metadata_append.csv | movies_metadata.csv |
| credits_append.csv | credits.csv |
| keywords_append.csv | keywords.csv |
| links_small_append.csv | links_small.csv |

Hver CSV har præcis 1.000 datarækker og én header, samme kolonner i samme rækkefølge som originalen, UTF-8 og komma som separator. Felter med kommaer er korrekt citeret. Lister og dictionaries er serialiseret som Python-literals med samme struktur som eksemplerne og kan læses med ast.literal_eval.

Ved manuel sammenføjning: medtag ikke headeren fra tilføjelsesfilen en ekstra gang. Brug helst csv/pandas, så citationstegn bevares. Dette eksempel skriver nye samlede filer og bevarer originalerne:

```python
from pathlib import Path
import pandas as pd

original = Path("sti/til/originale_filer")
additions = Path("sti/til/udpakket_datapakke")
destination = Path("samlede_filer")
destination.mkdir(exist_ok=True)

for stem in ["movies_metadata", "credits", "keywords", "links_small"]:
    old = pd.read_csv(original / f"{stem}.csv", dtype=str, keep_default_na=False)
    new = pd.read_csv(additions / f"{stem}_append.csv", dtype=str, keep_default_na=False)
    assert list(old.columns) == list(new.columns)
    pd.concat([old, new], ignore_index=True).to_csv(
        destination / f"{stem}.csv", index=False, encoding="utf-8"
    )
```

## ID'er og relationer

- Film-id'er: 900000001–900001000. Kontrolleret uden sammenfald med de fire uploadede originalfiler.
- movies_metadata.id = credits.id = keywords.id = links_small.tmdbId.
- links_small.movieId anvender samme lokale talinterval, kontrolleret mod originalens movieId.
- Person-id'er: 910000001–910000005; Peter, Kasper, Jonas, Katrine og Lasse (Peters hund). Kontrolleret mod originalens cast og crew.
- Eksisterende keyword-id'er genbruges ved præcist samme keyword-navn. Nye keywords starter ved 920000001.
- Samlinger: 930000001–930000100. Syntetisk produktionsselskab: 940000001.
- De nye id'er er LOKALE SYNTHETISKE id'er, ikke rigtige TMDb-opslag.
- imdb_id og imdbId er tomme, fordi der ikke findes faktiske IMDb-poster. Join via id/tmdbId. En pipeline, der kræver imdbId eller dropper alle rækker med tomme felter, skal undtage de syntetiske poster.
- Der er ikke ratings-rækker til disse nye film. Pakken kan bruges til indholdssøgning; den skaber ikke brugerinteraktioner til collaborative filtering.

## Historier og personer

250 film har hver af Peter Gravgaard, Kasper Siebrands, Jonas Holm Ingvorsen og Katrine Mie Thomsen som hovedperson. De øvrige roller varierer. Lasse er udelukkende Peters hund og er ikke vejlederen.

Grundlaget er brugerens beskrivelser: Peter laver mad og har hunden Lasse; Kasper dyrker friluftsliv og har svenske, norske og hollandske forbindelser; Jonas er håndboldtræner, har købt lejlighed i Hasseris og har arbejdet i IKEA; Katrine er flyttet fra Frederikshavn til Aalborg, har en islandsk kæreste og bliver humoristisk fejlklassificeret som kat. Alle fire læser DAKI på AAU.

Alle film, handlinger, udgivelsesdatoer og spilletider er opdigtede. Cast-navne repræsenterer fiktive versioner af gruppen, ikke faktiske skuespillerkrediteringer. Ingen rigtige kontaktoplysninger er medtaget. Produktionsselskabets navn og keywordet `synthetic fiction` markerer posterne som syntetiske uden at tilføje kolonner.

100 forskellige grundhistorier er hver kombineret med 10 alternative fortælleforløb: livestream, lavbudgetprojekt, mockumentary, deadline, overnatning, velgørenhedsauktion, modstridende manualer, simulation, skolebesøg og tavs demonstration. Det giver 1.000 unikke titler og beskrivelser. `belongs_to_collection` grupperer beslægtede varianter; de er alternative historier, ikke nødvendigvis kronologiske fortsættelser. Der er bevidst tilbagevendende temaer og formuleringer, så samlingen er ikke 1.000 uafhængige menneskeskrevne plots.

Titler, original_title og overviews er på engelsk, som i de viste kildedata. original_language og spoken_languages beskriver filmens fiktive talesprog: 500 dansk og 500 engelsk. Dansksprogede film har en engelsk originaltitel, hvilket er muligt for fiktive titler. original_language angiver IKKE beskrivelsens sprog. Filtrér derfor ikke engelske vs. danske beskrivelser ud fra dette felt.

runtime er minutter (18–140). release_date er en fiktiv dato mellem 2000-01-01 og 2026-10-16; det er filmens udgivelsesdato, ikke nødvendigvis handlingens tidspunkt. Alle er fiktion med komedie som mindst én genre. adult=False er et teknisk voksenindholdsflag og ikke en aldersklassifikation.

budget, revenue, popularity, vote_average og vote_count er 0 som neutrale pladsholdere, ikke målte tal. IMDb-referencer, homepage og billeder er tomme. crew er []: der opfindes ingen instruktørkrediteringer. status=Released er en fiktiv katalogstatus. Der medfølger ingen reelle film eller afspilningslinks.

## Brug til evaluering

Pakken er en tilføjelse til kataloget, ikke et færdigt ground-truth-testsæt. Relevansvurderinger og forventede svar skal laves separat. Hold varianter med samme collection-id sammen ved opdeling i træning/test, hvis I træner på disse data; ellers risikerer I lækage mellem beslægtede historier. Brug rigtige katalogdata ved siden af til at undersøge generalisering.

Kontrolleret: 1.000 rækker i hver fil, identiske headers med originalerne, entydige film-id'er, ingen sammenfald med eksisterende film- eller movieId'er, komplette joins, gyldige nested literals, unikke titler og beskrivelser, datoer, spilletider og rollefordeling.
