"""Local dense retrieval with the multilingual BGE-M3 model."""

from pathlib import Path
import os
import hashlib
import json
import tempfile

import numpy as np
import yaml

from config import load_yaml, project_path


DENSE_CONFIG = load_yaml("dense.yaml")
DEFAULT_MODEL = DENSE_CONFIG["model"]
DEFAULT_OLLAMA_HOST = DENSE_CONFIG["ollama_host"]
DEFAULT_CACHE_DIR = project_path(DENSE_CONFIG["cache_dir"])
DEFAULT_BATCH_SIZE = DENSE_CONFIG["batch_size"]
MAPPING_PATH = project_path("config/dense.yaml")


def movie_text(movie, mapping_path=MAPPING_PATH, field_config=None):
    """Index only the explicitly configured text fields, including PSM categories."""
    from .bm25_core import field_text
    if field_config is None:
        with open(mapping_path, encoding="utf-8") as stream:
            field_config = yaml.safe_load(stream) or {}
        field_config = field_config.get("metadata", field_config)
    return " ".join(field_text(movie, field) for field, config in field_config.items()
                    if _has_method(config, "dense")).strip()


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
                response = self.client.embed(model=self.model, input=batch)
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
        field_config=None,
    ):
        self.movies = movies
        self.model_name = model_name
        self.cache_path = Path(cache_path) if cache_path else None
        self.encoder = encoder
        self.batch_size = batch_size
        if field_config is None:
            with open(MAPPING_PATH, encoding="utf-8") as stream:
                field_config = yaml.safe_load(stream) or {}
            field_config = field_config.get("metadata", field_config)
        self.field_config = field_config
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

        texts = [movie_text(movie, field_config=self.field_config) for movie in self.movies]
        fingerprint = hashlib.sha256(json.dumps({
            "cache_version": 1, "model": self.model_name, "fields": self.field_config,
            "documents": [(movie.get("uid", movie.get("id")), text)
                          for movie, text in zip(self.movies, texts)],
        }, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if self.cache_path and self.cache_path.exists():
            try:
                with np.load(self.cache_path, allow_pickle=False) as cached:
                    embeddings = cached["embeddings"]
                    if (str(cached["fingerprint"].item()) == fingerprint
                            and embeddings.ndim == 2 and len(embeddings) == len(self.movies)
                            and np.isfinite(embeddings).all()):
                        self._embeddings = embeddings
                        return embeddings
            except (OSError, ValueError, KeyError, EOFError):
                pass  # Legacy, corrupt or incompatible cache: rebuild from the current input.
        embeddings = self._encode(texts)
        if (embeddings.ndim != 2 or len(embeddings) != len(self.movies)
                or not np.isfinite(embeddings).all()):
            raise ValueError("Invalid document embeddings")
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.cache_path.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    np.savez_compressed(handle, embeddings=embeddings, fingerprint=fingerprint)
                temporary.replace(self.cache_path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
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
