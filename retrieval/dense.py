"""Local dense retrieval with the multilingual BGE-M3 model."""

from pathlib import Path
import os

import numpy as np
import yaml

from config import load_yaml, project_path
from eval.tracing import operation, record_usage


DENSE_CONFIG = load_yaml("dense.yaml")
DEFAULT_MODEL = DENSE_CONFIG["model"]
DEFAULT_OLLAMA_HOST = DENSE_CONFIG["ollama_host"]
DEFAULT_CACHE_DIR = project_path(DENSE_CONFIG["cache_dir"])
DEFAULT_BATCH_SIZE = DENSE_CONFIG["batch_size"]
MAPPING_PATH = project_path("config/index_method_settings.yaml")


def movie_text(movie, mapping_path=MAPPING_PATH):
    """Build the text indexed by BGE-M3 from the same fields as BM25."""
    fields = ("title", "description", "director", "genres", "keywords", "cast", "content_type")
    with open(mapping_path, encoding="utf-8") as stream:
        mapping = yaml.safe_load(stream) or {}
        mapping = mapping.get("search_fields", mapping)
    return " ".join(
        (" ".join(str(item) for item in movie[field]) if isinstance(movie.get(field), (list, tuple))
         else str(movie.get(field) or ""))
        for field in fields
        if _has_method(mapping.get(field, {}), "dense")
    ).strip()


def _has_method(config, method):
    configured = config.get("method", [])
    if isinstance(configured, str):
        configured = [configured]
    return method in configured


class OllamaEncoder:
    """BGE-M3 encoder using Ollama's local embedding endpoint."""

    def __init__(self, model, host=None):
        self.model = model
        self.host = host or os.getenv("OLLAMA_HOST", DEFAULT_OLLAMA_HOST)
        self.client = None

    def encode(self, texts, **_):
        try:
            import ollama
            self.client = self.client or ollama.Client(host=self.host)
            batch_size = _.get("batch_size", DEFAULT_BATCH_SIZE)
            embeddings = []
            total = len(texts)
            for start in range(0, total, batch_size):
                batch = texts[start:start + batch_size]
                with operation("call", "Ollama embeddings", model=self.model, batch_size=len(batch)) as event:
                    response = self.client.embed(model=self.model, input=batch)
                    record_usage(event, response)
                embeddings.extend(response["embeddings"])
                completed = min(start + len(batch), total)
                if total > batch_size and (completed == total or completed % (batch_size * 10) == 0):
                    print(
                        f"Embedded {completed}/{total} documents with '{self.model}'.",
                        flush=True,
                    )
        except ImportError as exc:
            raise RuntimeError(
                "Dense retrieval requires the ollama Python client."
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"Could not create embeddings with Ollama model {self.model!r} "
                f"at {self.host}."
            ) from exc
        return np.asarray(embeddings, dtype=np.float32)


class BGERetriever:
    """Dense retriever backed by a locally cached BGE-M3 model.

    The encoder is loaded when ``prepare`` is called. A model-compatible
    encoder can be injected for tests and offline integrations.
    """

    def __init__(
        self,
        movies,
        model_name=DEFAULT_MODEL,
        cache_path=None,
        encoder=None,
        batch_size=DEFAULT_BATCH_SIZE,
    ):
        self.movies = movies
        self.model_name = model_name
        self.cache_path = Path(cache_path) if cache_path else None
        self.encoder = encoder
        self.batch_size = batch_size
        self._embeddings = None

    def _load_encoder(self):
        if self.encoder is not None:
            return self.encoder
        self.encoder = OllamaEncoder(self.model_name)
        return self.encoder

    def _encode(self, texts):
        encoder = self._load_encoder()
        return np.asarray(
            encoder.encode(
                texts,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            ),
            dtype=np.float32,
        )

    def _index(self):
        if self._embeddings is not None:
            return self._embeddings

        if self.cache_path and self.cache_path.exists():
            with np.load(self.cache_path) as cached:
                embeddings = cached["embeddings"]
                if len(embeddings) == len(self.movies):
                    print(f"Loaded dense index from {self.cache_path}.")
                    self._embeddings = embeddings
                    return embeddings

        print(
            f"Building dense index for {len(self.movies)} documents "
            f"with '{self.model_name}'..."
        )
        embeddings = self._encode([movie_text(movie) for movie in self.movies])
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(self.cache_path, embeddings=embeddings)
            print(f"Saved dense index to {self.cache_path}.")
        self._embeddings = embeddings
        return embeddings

    def prepare(self):
        """Load BGE-M3 and build or load this retriever's document vectors."""
        self._load_encoder()
        self._index()
        return self

    def search(self, query, limit=None):
        """Return ``(cosine_score, movie)`` pairs in descending score order."""
        if not query or not self.movies:
            return []
        query_embedding = self._encode([query])[0]
        scores = self._index() @ query_embedding
        order = np.argsort(-scores, kind="stable")
        requested = len(order) if limit is None else max(0, limit)
        return [(float(scores[row]), self.movies[row]) for row in order[:requested]]


__all__ = ["BGERetriever", "DEFAULT_MODEL", "movie_text"]
