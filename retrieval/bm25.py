"""
Wrapper around the original BM25 implementation.

This module exposes a small, easy‑to‑use interface that can be
imported from other parts of the project without pulling in the full
``bm25`` package.
"""

from pathlib import Path
import pickle
import json
from bm25.bm25 import BM25
from bm25.sources import SOURCES, load_source
from bm25.query_builder import run_query


class BM25Search:
    """Pre‑indexed BM25 search over the two PSM sources.

    Parameters
    ----------
    sources:
        Optional mapping of source names to ``load_source`` configs.  By
        default the two PSM sources defined in ``bm25.sources`` are
        loaded.
    """

    def _load_or_build_index(self, name):
        """Return a BM25 index for *name*, loading from disk if possible.

        The index is stored as a pickle in ``data/indexes/<name>.pkl``.
        If the file is missing, the source data is loaded, the BM25 index is built
        and written to disk for future runs.
        """
        index_dir = Path("data", "indexes")
        index_path = index_dir / f"{name}.pkl"
        if index_path.exists():
            with open(index_path, "rb") as f:
                return pickle.load(f)
        # Build new index
        movies = load_source(name)
        index = BM25(movies)
        index_dir.mkdir(parents=True, exist_ok=True)
        with open(index_path, "wb") as f:
            pickle.dump(index, f)
        return index

    def __init__(self, sources=None):
        if sources is None:
            sources = SOURCES
        # Build a BM25 index for each source, reusing existing pickles.
        self.indexes = {name: self._load_or_build_index(name) for name in sources}
        # Create a simple JSON file describing the index for easy reading.
        info_path = Path("retrieval", "index_info.json")
        if not info_path.exists():
            with open(info_path, "w") as f:
                json.dump({"title": "bm25", "description": "bm25"}, f)

    def search(self, filled, limit_per_source=5):
        """Run a BM25 query against every source.

        Parameters
        ----------
        filled:
            The list of ``(spec, value)`` pairs produced by the query
            builder.  See :func:`bm25.query_builder.run_query`.
        limit_per_source:
            How many hits to return per source.

        Returns
        -------
        dict
            Mapping from source name to a list of ``(score, movie)`` tuples.
        """
        return {
            name: run_query(index, filled, limit=limit_per_source)
            for name, index in self.indexes.items()
        }


__all__ = ["BM25Search"]
