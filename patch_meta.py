# patch_meta.py  (put in the project root, next to orchestrator.py)
#
# Rebuilds ONLY meta.pkl with the new fields (title, psm, broadcaster, source_url)
# so you don't have to re-embed for ~10 minutes. index.faiss is left untouched.
#
# Usage:
#   python patch_meta.py --psm1 data/bm25/psm1.xml --psm2 data/bm25/psm2.xml

import argparse
import pickle

from faiss_llm.index_state import META_PATH
from faiss_llm.ingestion import load_sources


def main(psm1_path: str, psm2_path: str):
    with open(META_PATH, "rb") as f:
        old = pickle.load(f)

    new = load_sources(psm1_path, psm2_path).to_dict(orient="records")

    # Safety check: the new records must line up 1:1 with the vectors already in the index.
    if len(old) != len(new):
        raise SystemExit(f"Record count differs ({len(old)} in meta.pkl vs {len(new)} in XML). "
                         "The XML files changed - rebuild the index with --build instead.")
    for i, (o, n) in enumerate(zip(old, new)):
        if o["id"] != n["id"] or o["text"] != n["text"]:
            raise SystemExit(f"Mismatch at position {i} (id {o['id']} vs {n['id']}). "
                             "Rebuild the index with --build instead.")

    with open(META_PATH, "wb") as f:
        pickle.dump(new, f)
    print(f"Patched {len(new)} records in {META_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--psm1", required=True)
    parser.add_argument("--psm2", required=True)
    args = parser.parse_args()
    main(args.psm1, args.psm2)