# Terminalchat på DAKI

Chatkode, katalog og BM25-indeks kører på `daki-worker-1` (`172.24.198.43`).
FunctionGemma og gpt-oss nås på DAKI-modelserveren (`172.24.198.45:11434`).
Mac'en viser kun terminalen og sender tastetryk over SSH.

Start fra en terminal på Mac'en, mens VPN er tilsluttet:

```sh
ssh -t daki-worker-1 /home/daki/p5-minio-chat/start-chat
```

Hvis SSH-aliaset ikke findes på en anden computer, er adressen:

```sh
ssh -t daki@172.24.198.43 /home/daki/p5-minio-chat/start-chat
```

Vent på `Du:`. Prøv `Find Gottesgarten`. Skriv `exit` for at afslutte.
Hvert spørgsmål er selvstændigt; der er endnu ingen samtalehukommelse.
Svartiden afhænger af den fælles modelserver og kan være flere minutter.

Kun opstartskontrol, uden svargenerering:

```sh
ssh daki-worker-1 /home/daki/p5-minio-chat/start-chat --check
```

## Datagrundlag

Starten bruger en selvstændig, checksum-verificeret kopi af MinIO-baselinen
`psm-3cat-ard-v1`, med 2.644 3Cat- og 4.611 ARD-poster og metadatareference
29. oktober 2026. `LOCAL HISTORICAL BASELINE` i terminalen betyder, at filerne
læses på worker 1; de læses ikke fra din Mac.

En frisk daglig release er ikke tilkoblet denne session endnu. Den skal først
godkendes af refresh-jobbet, og interaktiv MinIO-adgang skal konfigureres særskilt.
Jenkins-credentials er ikke kopieret til SSH-mappen. `--daily` kræver, at
MinIO-nøglerne er sat på worker 1, og at en godkendt release findes.

## Installation og version

- Chatmappe: `/home/daki/p5-minio-chat/`.
- Kode: `releases/19654e34c9a124221b72e941d1997ee629f5f215/`.
- Eget Python-miljø: `/home/daki/p5-minio-chat/.venv/`.
- Indeks og kørselsforløb gemmes inde i chatversionens egen mappe.
- Launcher: `/home/daki/p5-minio-chat/start-chat`.

Koden kommer fra integrationsbranchens Git-arkiv. Baselinefilerne er kopieret
fra den eksisterende MinIO-cache på worker 1 efter kontrol af manifest,
filstørrelser og SHA-256. Der skrives ikke i Jenkins-workspaces. Ændringer i
GitHub/Forgejo opdaterer ikke automatisk denne versionsmærkede chatinstallation.

Det fælles modeljob og Ollama-service er ikke ændret. Chatten bruger de modeller,
der allerede er installeret, og kræver ingen installation på Mac'en ud over SSH.
