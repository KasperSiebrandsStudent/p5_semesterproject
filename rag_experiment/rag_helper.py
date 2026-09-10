def search(vector_db, model, query, n_results=10):
    query_embedding = model.encode(query)
    results = vector_db.query(
        query_embeddings=[query_embedding.tolist()],
        n_results=n_results
    )

    return results["documents"][0]


def search_with_ids(vector_db, model, query, n_results=10):
    # same search, but also returns the tmdb movie id per chunk so metrics can
    # match on id instead of on title text
    query_embedding = model.encode(query)
    results = vector_db.query(
        query_embeddings=[query_embedding.tolist()],
        n_results=n_results,
        include=["documents", "metadatas"]
    )

    documents = results["documents"][0]
    metadatas = results["metadatas"][0]

    # en database bygget foer movie_id blev gemt har ingen metadata paa sine chunks
    if not metadatas or metadatas[0] is None:
        raise RuntimeError(
            "vector databasen har ingen movie_id metadata. "
            "slet ./chroma_db og byg den igen (python run_pipeline.py, svar 'ex0')"
        )

    movie_ids = [m["movie_id"] for m in metadatas]

    return documents, movie_ids