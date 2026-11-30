"""Build or update the Qdrant database with the programmes of every PSM in config/psm.yaml.

    python -m data.psm.build_database             # configured limit
    python -m data.psm.build_database --unlimited # ignore the configured catalogue limit
    python -m data.psm.build_database --fresh     # start over, after a change in the mapping

Only the programmes that are not in the database yet are fetched and embedded
with BGE-M3. The ones that are gone from the catalogue are deleted, and the rest
keep their point id. Afterwards the dense index of the chat is written from the
vectors in the database, and the BM25 index is removed, so the next start of
the chat builds it again from the new records.

Live TV is not stored here: the chat reads it from the programme guides when
it is asked (data/psm/live.py). Live records an older build stored are deleted.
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
    parser.add_argument("--all", action="store_true", help="legacy alias; configured limit still applies")
    parser.add_argument("--unlimited", action="store_true", help="ignore the configured catalogue limit")
    parser.add_argument("--fresh", action="store_true", help="re-fetch and replace the selected catalogue records")
    parser.add_argument("--source", choices=sorted(CONFIG.get("sources", {})), help="update only this broadcaster")
    args = parser.parse_args()

    # a benchmark run needs the same catalogue from start to end (eval/benchmark/freeze.py)
    from eval.benchmark.freeze import lock_holder
    holder = lock_holder()
    if holder:
        parser.exit(1, f"The catalogue is frozen by benchmark run {holder.get('run')} since {holder.get('since')}. "
                       "Wait until it is done.\n")

    catalogue_sources = [name for name, config in CONFIG.get("sources", {}).items()
                         if config.get("catalogue", True)]
    if args.source and args.source not in catalogue_sources:
        parser.error(f"{args.source} does not provide a catalogue")
    num_sources = len(catalogue_sources) or 1
    if args.limit is not None:
        limit = args.limit
    elif args.unlimited:
        limit = None
    elif "limit" in CONFIG and CONFIG["limit"] is not None:
        limit = max(1, CONFIG["limit"] // num_sources)
    else:
        limit = CONFIG.get("limit_per_source")

    client = connect()
    stored_points = read(client)
    stored = {
        (point.payload["source"], point.payload["id"]): point.id
        for point in stored_points if not point.payload.get("live")
    }
    # live TV is read from the programme guide, so live slots are not kept in the database
    old_live = [point.id for point in stored_points if point.payload.get("live")]

    in_catalogue, new = set(), []
    skipped_groups = []
    selected_sources = [args.source] if args.source else catalogue_sources
    for source in selected_sources:
        print(f"Fetching {source} (limit {limit})...", flush=True)
        known = [] if args.fresh else [programme_id for psm, programme_id in stored if psm == source]
        ids, found = records(source, limit, known, skipped_groups=skipped_groups)
        print(f"{len(ids)} programmes in {source}, {len(found)} of them new.", flush=True)
        in_catalogue.update((source, programme_id) for programme_id in ids)
        new.extend(found)

    partial = bool(skipped_groups)
    if partial:
        print(f"WARNING: Incomplete catalogue; skipped {len(skipped_groups)} item(s) or group(s): "
              + ", ".join(map(str, skipped_groups)), flush=True)
        print("Existing catalogue records will be kept. Retry the build to collect skipped items.", flush=True)
        if args.fresh:
            # An incomplete fresh fetch must not replace or duplicate existing records.
            new = [record for record in new if (record["source"], record["id"]) not in stored]
    gone = ([point_id for key, point_id in stored.items() if key[0] in selected_sources and key not in in_catalogue]
            if limit is None and not partial else [])
    gone.extend(old_live)
    print(f"Embedding {len(new)} new programmes and deleting {len(gone)} that are gone...", flush=True)
    vectors = embed(new) if new else []
    if args.fresh and not partial:
        # Replace only the selected source, preserving all other broadcasters.
        gone.extend(point_id for key, point_id in stored.items()
                    if key[0] in selected_sources and point_id not in gone)
    update(client, new, vectors, gone)
    print(f"{len(read(client))} programmes in {CONFIG['database']}.")
    write_indexes(client)
    client.close()


if __name__ == "__main__":
    main()
