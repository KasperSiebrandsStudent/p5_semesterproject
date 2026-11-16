"""Build the Qdrant database with the programmes of every PSM in config/psm.yaml.

    python -m data.psm.build_database             # limit_per_source from the config
    python -m data.psm.build_database --all       # the whole catalogues

Each programme is stored with its BGE-M3 embedding and our fields as payload.
The search indexes in data/indexes are removed, so the next start builds them
again from the new records.
"""
import argparse

from qdrant_client import QdrantClient, models

from config import load_yaml, project_path
from data.psm.mapping import records
from retrieval.dense import DEFAULT_MODEL, OllamaEncoder, movie_text

CONFIG = load_yaml("psm.yaml")


def connect():
    return QdrantClient(path=str(project_path(CONFIG["database"])))


def embed(programmes):
    """The same text as the search indexes use, lists written as words."""
    texts = [movie_text({field: " ".join(value) if isinstance(value, list) else value
                         for field, value in programme.items()}) for programme in programmes]
    return OllamaEncoder(DEFAULT_MODEL).encode(texts)


def store(client, programmes, vectors):
    """Replace the collection with these programmes. Point ids are 1, 2, 3..."""
    collection = CONFIG["collection"]
    if client.collection_exists(collection):
        client.delete_collection(collection)
    client.create_collection(collection, vectors_config=models.VectorParams(
        size=len(vectors[0]), distance=models.Distance.COSINE))
    points = [models.PointStruct(id=number, vector=vector.tolist(), payload=programme)
              for number, (programme, vector) in enumerate(zip(programmes, vectors), start=1)]
    for start in range(0, len(points), 256):
        client.upsert(collection, points[start:start + 256])


def remove_old_indexes():
    """The indexes of the sources that are read from the database (config/sources.yaml)."""
    index_dir = project_path(load_yaml("index_method_settings.yaml")["index_dir"])
    dense_dir = project_path(load_yaml("dense.yaml")["cache_dir"])
    for name, source in load_yaml("sources.yaml")["sources"].items():
        if "psm" in source:
            (index_dir / f"{name}.pkl").unlink(missing_ok=True)
            (dense_dir / f"{name}.npz").unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=CONFIG["limit_per_source"])
    parser.add_argument("--all", action="store_true", help="fetch the whole catalogues")
    args = parser.parse_args()
    limit = None if args.all else args.limit

    programmes = []
    for source in CONFIG["sources"]:
        print(f"Fetching {source} (limit {limit})...", flush=True)
        found = records(source, limit)
        print(f"{len(found)} programmes from {source}.", flush=True)
        programmes.extend(found)

    print(f"Embedding {len(programmes)} programmes...", flush=True)
    vectors = embed(programmes)
    client = connect()
    store(client, programmes, vectors)
    print(f"Stored {client.count(CONFIG['collection']).count} programmes in {CONFIG['database']}.")
    client.close()
    remove_old_indexes()


if __name__ == "__main__":
    main()
