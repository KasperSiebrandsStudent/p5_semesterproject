def search(vector_db, model, query, n_results=10):
    query_embedding = model.encode(query)
    results = vector_db.query(
        query_embeddings=[query_embedding.tolist()],
        n_results=n_results
    )

    return results["documents"][0]