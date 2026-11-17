"""Build or update the Qdrant database with the programmes of every PSM in config/psm.yaml.

    python -m data.psm.build_database             # limit_per_source from the config
    python -m data.psm.build_database --all       # the whole catalogues
    python -m data.psm.build_database --fresh     # start over, after a change in the mapping

Only the programmes that are not in the database yet are fetched and embedded
with BGE-M3. The ones that are gone from the catalogue are deleted, and the rest
keep their point id. Afterwards the dense index of the chat is written from the
vectors in the database, and the BM25 index is removed, so the next start of
the chat builds it again from the new records.
"""
import argparse

import numpy as np

from config import load_yaml, project_path
from data.psm.database import CONFIG, connect, read, update
from data.psm.mapping import records
from retrieval.dense import DEFAULT_MODEL, OllamaEncoder, movie_text


def embed(programmes):
    """The same text as the search indexes use, lists written as words."""
    texts = [movie_text({field: " ".join(value) if isinstance(value, list) else value
                         for field, value in programme.items()}) for programme in programmes]
    return OllamaEncoder(DEFAULT_MODEL).encode(texts)


def write_indexes(client):
    """The indexes of the sources that are read from the database (config/sources.yaml)."""
    index_dir = project_path(load_yaml("index_method_settings.yaml")["index_dir"])
    dense_dir = project_path(load_yaml("dense.yaml")["cache_dir"])
    dense_dir.mkdir(parents=True, exist_ok=True)
    for name, source in load_yaml("sources.yaml")["sources"].items():
        if "psm" in source:
            (index_dir / f"{name}.pkl").unlink(missing_ok=True)
            vectors = [point.vector for point in read(client, source["psm"], vectors=True)]
            np.savez_compressed(dense_dir / f"{name}.npz", embeddings=np.asarray(vectors, dtype=np.float32))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=CONFIG["limit_per_source"])
    parser.add_argument("--all", action="store_true", help="fetch the whole catalogues")
    parser.add_argument("--fresh", action="store_true", help="delete the database first and fetch everything again")
    args = parser.parse_args()
    limit = None if args.all else args.limit

    client = connect()
    if args.fresh and client.collection_exists(CONFIG["collection"]):
        client.delete_collection(CONFIG["collection"])
    stored = {(point.payload["source"], point.payload["id"]): point.id for point in read(client)}

    in_catalogue, new = set(), []
    for source in CONFIG["sources"]:
        print(f"Fetching {source} (limit {limit})...", flush=True)
        known = [programme_id for psm, programme_id in stored if psm == source]
        ids, found = records(source, limit, known)
        print(f"{len(ids)} programmes in {source}, {len(found)} of them new.", flush=True)
        in_catalogue.update((source, programme_id) for programme_id in ids)
        new.extend(found)

    gone = [point_id for key, point_id in stored.items() if key not in in_catalogue]
    print(f"Embedding {len(new)} new programmes and deleting {len(gone)} that are gone...", flush=True)
    update(client, new, embed(new) if new else [], gone)
    print(f"{len(read(client))} programmes in {CONFIG['database']}.")
    write_indexes(client)
    client.close()


if __name__ == "__main__":
    main()
