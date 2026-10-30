# faiss_llm/search.py
# Search logic for the FAISS experiment (used by chat.py).

import os

# macOS: torch and faiss each bundle their own OpenMP runtime, and using both in one process
# makes index.search() segfault. These must be set before either library is loaded.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")

# Import faiss (via index_state) BEFORE torch/sentence-transformers - the order matters.
from .index_state import load  # noqa: E402
import faiss  # noqa: E402

faiss.omp_set_num_threads(1)

import numpy as np  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402

from bm25.query_builder import matches, to_number  # noqa: E402  (same filters as BM25)

# Load the FAISS index and the metadata once.
index, meta = load()
model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device="cpu")


def embed_query(q: str):
    """Return the embedding for a single query string."""
    return model.encode([q], batch_size=1, show_progress_bar=False)[0]


def run_query(filled, limit=5):
    """FAISS version of query_builder.run_query.

    `filled` is the list of (spec, value) pairs parsed from the LLM's filled XML template.
    Fields with mode "search" form the semantic query; every other field is a filter.
    Returns a list of (score, movie) tuples, best first - same shape as the BM25 experiment.
    """
    search_text = " ".join(value for spec, value in filled if spec.get("mode") == "search")
    filters = [(spec, value) for spec, value in filled if spec.get("mode") != "search"]

    if search_text:
        vec = embed_query(search_text)
        # With filters, rank the whole index first and filter afterwards (like BM25 does),
        # otherwise a strict filter could remove all of the top-k hits.
        k = index.ntotal if filters else limit
        D, I = index.search(np.ascontiguousarray([vec], dtype="float32"), k)
        ranked = ((float(s), meta[i]) for s, i in zip(D[0], I[0]) if i >= 0)
    else:
        # Only filters, no topic: order by rating, as the BM25 experiment does.
        ranked = sorted(
            ((to_number(m.get("rating")) or 0.0, m) for m in meta),
            key=lambda pair: pair[0],
            reverse=True,
        )

    hits = []
    for score, movie in ranked:
        if all(matches(movie, spec, value) for spec, value in filters):
            hits.append((score, movie))
            if len(hits) >= limit:
                break
    return hits