"""Build or update the Qdrant database with the programmes of every PSM in config/psm.yaml.

    python -m data.psm.build_database             # configured limit
    python -m data.psm.build_database --unlimited # ignore the configured catalogue limit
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
    parser.add_argument("--limit", type=int, default=None, help="limit per source (or total divided by sources)")
    parser.add_argument("--live-limit", type=int, default=None, help="limit of live schedule items per channel (0 to disable)")
    parser.add_argument("--all", action="store_true", help="legacy alias; configured limit still applies")
    parser.add_argument("--unlimited", action="store_true", help="ignore the configured catalogue limit")
    parser.add_argument("--fresh", action="store_true", help="delete the database first and fetch everything again")
    args = parser.parse_args()

    num_sources = len(CONFIG.get("sources", {})) or 1
    if args.limit is not None:
        limit = args.limit
    elif args.unlimited:
        limit = None
    elif "limit" in CONFIG and CONFIG["limit"] is not None:
        limit = max(1, CONFIG["limit"] // num_sources)
    else:
        limit = CONFIG.get("limit_per_source")

    live_limit = args.live_limit if args.live_limit is not None else CONFIG.get("live_limit_per_channel", 0)

    client = connect()
    if args.fresh and client.collection_exists(CONFIG["collection"]):
        client.delete_collection(CONFIG["collection"])
    stored_points = read(client)
    stored = {(point.payload["source"], point.payload["id"]): point.id for point in stored_points}
    stored_live_uids = {
        point.payload.get("uid") for point in stored_points if point.payload.get("live")
    }

    in_catalogue, new = set(), []
    for source in CONFIG["sources"]:
        print(f"Fetching {source} (limit {limit})...", flush=True)
        known = [programme_id for psm, programme_id in stored if psm == source]
        ids, found = records(source, limit, known)
        print(f"{len(ids)} programmes in {source}, {len(found)} of them new.", flush=True)
        in_catalogue.update((source, programme_id) for programme_id in ids)
        new.extend(found)

    live_refreshed = bool(live_limit and live_limit > 0)
    if live_refreshed:
        print(f"Extracting live channel schedules ({live_limit} items per channel)...", flush=True)
        from data.psm.live import extract_all_live
        live_records = extract_all_live(limit_per_channel=live_limit)
        live_new = 0
        for rec in live_records:
            source = rec["source"]
            key = (source, rec["id"])
            in_catalogue.add(key)
            new.append(rec)
            if rec.get("uid") not in stored_live_uids:
                live_new += 1
        print(f"{len(live_records)} live programmes extracted across channels, {live_new} of them new.", flush=True)

    gone = [point_id for key, point_id in stored.items() if key not in in_catalogue] if limit is None else []
    if live_refreshed:
        current_live_uids = {programme.get("uid") for programme in new if programme.get("live")}
        gone.extend(
            point.id for point in stored_points
            if point.payload.get("live") and point.payload.get("uid") not in current_live_uids
        )
        gone = list(set(gone))
    print(f"Embedding {len(new)} new programmes and deleting {len(gone)} that are gone...", flush=True)
    update(client, new, embed(new) if new else [], gone)
    print(f"{len(read(client))} programmes in {CONFIG['database']}.")
    write_indexes(client)
    client.close()


if __name__ == "__main__":
    main()
