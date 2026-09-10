"""
Oversætter facit-titlerne fra ground_truth.csv til TMDB-id'er, så metrics kan matche
på id i stedet for på titel-tekst.

Kortet bygges fra vektordatabasen selv, ikke fra movies_metadata.csv. Det er med vilje:
databasen indeholder kun de MAX_MOVIES film der faktisk er indekseret, og det er præcis
dét, der skærer antallet af tvetydige titler ned (samme titel, flere id'er) fra 79 til 12.

Tvetydighed håndteres som accept-mængde: en facit-titel tæller som fundet, hvis ET
hvilket som helst af dens id'er blev hentet. Fx findes "101 Dalmatians" som både 1961-
og 1996-udgaven, og facit er skrevet på titelniveau, så begge accepteres. Det er lige så
lempeligt som den gamle titel-matchning, altså ingen forringelse - men det er en
begrænsning, der bør nævnes i rapporten.
"""


def build_title_id_map(vector_db):
    # include er eksplicit, så de ~5700 embeddings ikke hentes med
    data = vector_db.get(include=["metadatas"])

    title_map = {}
    for meta in data["metadatas"]:
        title = meta["title"].strip().lower()
        title_map.setdefault(title, set()).add(meta["movie_id"])

    return title_map


def resolve_titles(title_map, relevant_titles):
    # én mængde af accepterede id'er pr. facit-titel
    id_sets = []
    for title in relevant_titles:
        ids = title_map.get(title.strip().lower())
        if not ids:
            print(f"[DEBUG] facit-titel findes ikke i vektordatabasen: {title!r}")
            continue

        id_sets.append(ids)

    return id_sets
