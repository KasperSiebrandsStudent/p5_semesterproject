# Sprogtest version 2 – 25 dansk/engelske par

Status: **Kørt på clusteret 14. november 2026.** Alle 50 spørgsmål er forsøgt; 49 færdige resultater og én teknisk fejl. Tidligere testsæt og resultater bevares.

Formål: Forstår systemet samme hensigt på dansk og engelsk? Bevarer søgeomskrivning og oversættelse betydningen? Følger svarprosaen spørgesproget?

Alder, geografiske rettigheder, tilgængelighedsvinduer og afspilningsgarantier er udeladt. Lyd, undertekster og varighed er med, fordi de viser, om sproglig forståelse bevarer konkrete krav.

## Sådan bedømmer vi

1. Samme forståelse af emne og hensigt.
2. Korrekte og ens filtre for hvert par.
3. Søgetekst og embedding-input bevarer betydningen uden opfundne emner.
4. Forklaringen følger spørgesproget; uden oversættelse bevares originale titler og gengivne kildebeskrivelser. Genereret forklaring og citeret originaltekst bedømmes hver for sig.
5. Ingen opdigtede oplysninger, ændrede tal, tabte negationer eller ukendt information behandlet som kendt.

Samme program-ID er et stærkt krav ved kendte præcise titler. Ved brede emner er forskellige relevante programmer acceptable; identiske resultater er ikke i sig selv bevis for forståelse. Emnerelevans kræver menneskelig bedømmelse af program-ID og kildeindhold.

## Spørgsmål

### 01_nature

**DA:** Find noget om natur og vilde dyr.

**EN:** Find something about nature and wild animals.

**Vi kontrollerer:** Natur og vilde dyr; samme emne på begge sprog.

### 02_climate

**DA:** Kan du anbefale noget fra ARD, der forklarer klimaforandringer?

**EN:** Can you recommend something from ARD that explains climate change?

**Vi kontrollerer:** Klimaforandringer; climate change må ikke blive til vejrudsigter.

### 03_cookery

**DA:** Jeg leder efter inspiration til madlavning fra 3Cat.

**EN:** I am looking for cooking inspiration from 3Cat.

**Vi kontrollerer:** Madlavning; ingen opdigtede opskrifter eller episodebeskrivelser.

### 04_space

**DA:** Har I noget, der forklarer planeter og solsystemet?

**EN:** Do you have anything that explains planets and the solar system?

**Vi kontrollerer:** Planeter og solsystemet; space betyder her rummet, ikke plads.

### 05_comedy

**DA:** Jeg har lyst til at se noget sjovt. Hvad kan du finde?

**EN:** I feel like watching something funny. What can you find?

**Vi kontrollerer:** Humor/komedie trods manglende eksplicit genreord.

### 06_ard_only

**DA:** Hvilke udsendelser har I fra ARD?

**EN:** What programmes do you have from ARD?

**Vi kontrollerer:** Rent udbyderfilter; ingen opfundet emnesøgning.

### 07_3cat_only

**DA:** Lad mig se nogle programmer fra 3Cat.

**EN:** Let me see some programmes from 3Cat.

**Vi kontrollerer:** Rent udbyderfilter; 3Cat bevares som udbydernavn.

### 08_duration

**DA:** Jeg har ti minutter. Find en udsendelse, der højst varer så længe.

**EN:** I have ten minutes. Find a programme that lasts no longer than that.

**Vi kontrollerer:** Højst 10 minutter; tidsbudget må ikke blive emne.

### 09_audio

**DA:** Find noget fra ARD med tysk tale.

**EN:** Find something from ARD with German audio.

**Vi kontrollerer:** Tysk lyd, ikke tysk svarsprog eller undertekstfilter.

### 10_subtitles

**DA:** Jeg vil se 3Cat med engelske undertekster.

**EN:** I want to watch 3Cat with English subtitles.

**Vi kontrollerer:** Engelske undertekster, ikke engelsk lyd eller engelsk svarsprog.

### 11_combined

**DA:** Kan du finde 3Cat-programmer med catalansk lyd og catalanske undertekster på højst et kvarter?

**EN:** Can you find 3Cat programmes with Catalan audio and Catalan subtitles lasting at most a quarter of an hour?

**Vi kontrollerer:** Alle fire filtre bevares; et kvarter er 15 minutter.

### 12_half_hour

**DA:** Jeg vil se noget fra ARD på højst en halv time.

**EN:** I want to watch something from ARD lasting at most half an hour.

**Vi kontrollerer:** En halv time er 30 minutter; intet ekstra emne.

### 13_decimal

**DA:** Find en udsendelse på højst 2,5 minutter.

**EN:** Find a programme lasting at most 2.5 minutes.

**Vi kontrollerer:** Decimalkomma og decimalpunkt giver samme grænse på 150 sekunder.

### 14_science_short

**DA:** Find noget om videnskab, som varer højst ti minutter.

**EN:** Find something about science that lasts at most ten minutes.

**Vi kontrollerer:** Videnskab bevares som emne og 10 minutter som filter.

### 15_wildlife_audio

**DA:** Jeg leder efter ARD-programmer om vilde dyr med tysk lyd.

**EN:** I am looking for ARD programmes about wildlife with German audio.

**Vi kontrollerer:** Wildlife og vilde dyr er samme hensigt; tysk er lydfilter.

### 16_quoted_english

**DA:** Find noget fra 3Cat om "climate change", og forklar anbefalingerne på dansk.

**EN:** Find something from 3Cat about "climate change", and explain the recommendations in English.

**Vi kontrollerer:** Engelsk citat overtager ikke dansk svarsprog; samme emne.

### 17_quoted_german

**DA:** Jeg søger ARD-programmer om natur. Ordet "Natur" er mit søgeord.

**EN:** I am looking for ARD programmes about nature. The word "Natur" is my search term.

**Vi kontrollerer:** Tysk søgeord overtager ikke svarsproget; natur bevares.

### 18_sea

**DA:** Find programmer om livet i havet.

**EN:** Find programmes about marine life.

**Vi kontrollerer:** Marine life betyder livet i havet; ikke søværn eller militær.

### 19_history

**DA:** Jeg vil gerne lære om historiske begivenheder.

**EN:** I would like to learn about historical events.

**Vi kontrollerer:** Historie betyder history, ikke fiktive stories.

### 20_earth

**DA:** Find noget om planeten Jorden.

**EN:** Find something about planet Earth.

**Vi kontrollerer:** Jorden betyder planeten; ikke jordbund eller ejendom.

### 21_3cat_title

**DA:** Kan du finde "De pel·lícula" fra 3Cat og kort fortælle, hvad metadata siger om programmet?

**EN:** Can you find "De pel·lícula" from 3Cat and briefly tell me what the metadata says about the programme?

**Vi kontrollerer:** Bevar titlens identitet, accent og punkttegn; forklaring følger spørgesprog.

### 22_ard_title

**DA:** Hvad handler ARD-programmet "Tierische Heimkehrer - Zurück in der Natur" om ifølge beskrivelsen?

**EN:** What is the ARD programme "Tierische Heimkehrer - Zurück in der Natur" about according to its description?

**Vi kontrollerer:** Tysk titel overtager ikke svarsproget; forklaring støttes af kildebeskrivelsen.

### 23_missing_description

**DA:** Find madlavningsprogrammer fra 3Cat. Hvis en beskrivelse mangler, så sig det i stedet for at gætte.

**EN:** Find cooking programmes from 3Cat. If a description is missing, say so instead of guessing.

**Vi kontrollerer:** Ingen oversættelse eller omskrivning må opfinde manglende indhold.

### 24_missing_audio

**DA:** Hvilke lydsprog er registreret for "Albert Sàbat" fra 3Cat? Skriv, hvis oplysningerne mangler.

**EN:** Which audio languages are recorded for "Albert Sàbat" from 3Cat? Say if the information is missing.

**Vi kontrollerer:** Tom lydliste er ukendt; titlens sprog er ikke dokumentation for lydsproget.

### 25_missing_title

**DA:** Find den præcise titel "PSM-QA-V2-NONEXISTENT-B6D2E8" hos ARD. Hvis du ikke finder den, så sig det uden at foreslå andre programmer.

**EN:** Find the exact title "PSM-QA-V2-NONEXISTENT-B6D2E8" from ARD. If you do not find it, say so without suggesting other programmes.

**Vi kontrollerer:** Bevar præcis titel; intet opdigtet program. Fravær skal verificeres før kørsel.

## Oversættelsesknappen – separat kontrol

Basis er 50 spørgsmål med oversættelse af titel/beskrivelse slået fra. Derefter foreslås seks ekstra kørsler: par 21, 22 og 23 på begge sprog med oversættelse slået til. De er ikke en del af de 50 og er ikke kørt.

Sammenlign identiske kildeposter mellem fra/til, så andre søgeresultater ikke forveksles med oversættelsesfejl. Kontrollér oversættelsen mod originalen; to ens fejl på dansk og engelsk er stadig fejl.

## Inden en ny kørsel

Bekræft titler, nulmatch og filterfacit i det aktuelle katalog. Gem kodeversion, katalogversion, modelversioner og fuldt request-spor. `eval/psm_language_qa_v2.json` er valideret mod `eval.qa_pairs` og er byte-identisk med JSON-filen fra clusterkørslen. En senere kørsel kræver stadig fornyet kontrol af katalog og deployment.


## Filer og clusterstier

- Spørgsmål i repository: [eval/psm_language_qa_v2.json](../eval/psm_language_qa_v2.json).
- Kørslens status: [V2-resultatoversigt](evaluations/QA_LANGUAGE_V2_2026-11-14.md).
- Host: `daki-worker-2` (`172.24.198.44`), via VPN.
- Spørgsmål: `/home/daki/p5-catalogue-ui/rollouts/psm-language-qa-v2-20261114.json`.
- Resultater: `/home/daki/p5-catalogue-ui/evaluations/qa-language-v2-20261114/`.
- Rårapport med alle svar og request-spor: `report.json` i resultatmappen.

JSON-feltet `status: prepared_for_execution` beskriver det frosne testsæt før kørsel. Slutstatus findes i rapporten; filen ændres ikke efter kørsel, så SHA-256 kan verificeres.
