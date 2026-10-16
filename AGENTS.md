# Fælles projektkontekst

Læs `PROJEKTSTATUS.md`, når du starter eller fortsætter arbejde i projektet.
Filen giver fælles status til Codex i VS Code og desktopappen, når begge bruger
denne projektmappe. Den erstatter ikke chathistorikken.

Bevar projektets enkle, eksperimentelle kodestil. Undgå uopfordret
refaktorering, fælles klassehierarkier, type hints og stiloprydning.
Se også `CLAUDE.md`, hvis filen findes lokalt.

Den syntetiske BM25-pipeline ligger separat i `bm25_med_syntetisk_data/`.
Bevar adskillelsen fra `bm25/` og `rag_experiment/`.

Brug Conda-miljøet `p5` til Python-kørsler. Se kommandoer i pipeline-mappens
README. Originale CSV-filer og genererede kataloger er gitignored og findes
derfor ikke nødvendigvis i andre checkouts eller worktrees.

Opdater `PROJEKTSTATUS.md` efter væsentlige ændringer med de faktiske ændringer,
verifikation og resterende arbejde. Skriv ikke credentials eller tokens i filen.
