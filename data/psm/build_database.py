"""Build the Qdrant database with the programmes of every PSM in config/psm.yaml.

    python -m data.psm.build_database             # limit_per_source from the config
    python -m data.psm.build_database --all       # the whole catalogues

Each programme is stored with its BGE-M3 embedding and our fields as payload.
The search indexes in data/indexes are removed, so the next start builds them
again from the new records.
"""
import argparse

from config import load_yaml, project_path
from data.psm.database import CONFIG, connect, store
from data.psm.mapping import records
from retrieval.dense import DEFAULT_MODEL, OllamaEncoder, movie_text


def embed(programmes):
    """The same text as the search indexes use, lists written as words."""
    texts = [movie_text({field: " ".join(value) if isinstance(value, list) else value
                         for field, value in programme.items()}) for programme in programmes]
    return OllamaEncoder(DEFAULT_MODEL).encode(texts)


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
