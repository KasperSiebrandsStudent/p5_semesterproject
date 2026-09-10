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
    movie_ids = [m["movie_id"] for m in results["metadatas"][0]]

    return documents, movie_ids