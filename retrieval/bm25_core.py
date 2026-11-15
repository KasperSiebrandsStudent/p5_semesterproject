"""
Field-aware BM25 search for the DVB-I movie catalogue.

Each field in config/index_method_settings.yaml with method including "bm25"
gets its own BM25 index. A row's score is the weighted sum of its per-field
scores.
Fields with any other method are not indexed; they are only used as typed
filters in models/query_builder.py.
"""

import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

from config import load_yaml, project_path

TOKEN_RE = re.compile(r"\w+", re.UNICODE)
INDEX_METHOD_CONFIG = load_yaml("index_method_settings.yaml")
FIELD_CONFIG_PATH = project_path("config/index_method_settings.yaml")

# Some loaders store a field under a different key. Try these in order.
FIELD_ALIASES = {
    "cast": ["cast", "castList"],
}


def has_method(config, method):
    configured = config.get("method", [])
    if isinstance(configured, str):
        configured = [configured]
    return method in configured


def tokenize(text):
    return TOKEN_RE.findall(str(text).lower())


def load_field_config(path=FIELD_CONFIG_PATH):
    if path == FIELD_CONFIG_PATH:
        return INDEX_METHOD_CONFIG["search_fields"]
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    return {name: dict(cfg or {}) for name, cfg in config.items()}


def field_text(movie, field):
    """Return one field of a movie as plain text, joining lists with spaces."""
    for key in FIELD_ALIASES.get(field, [field]):
        value = movie.get(key)
        if value:
            if isinstance(value, (list, tuple)):
                return " ".join(str(v) for v in value)
            return str(value)
    return ""


def load_movies(xml_file):
    """Load movie records from a DVB-I XML catalogue."""
    root = ET.parse(xml_file).getroot()
    movies = []
    for movie in root.findall("./serviceList/service/contentGuide/movie"):
        values = {
            "id": movie.get("id", ""),
            "title": movie.findtext("title", ""),
            "description": movie.findtext("description", ""),
            "releaseDate": movie.findtext("releaseDate", ""),
            "rating": movie.findtext("rating", ""),
            "director": movie.findtext("director", ""),
            "genres": " ".join(node.text or "" for node in movie.findall("./genres/genre")),
            "keywords": " ".join(
                node.text or "" for node in movie.findall("./keywords/keyword")
            ),
            "cast": " ".join(node.text or "" for node in movie.findall("./cast/actor")),
        }
        movies.append(values)
    return movies


class BM25Field:
    """BM25 over one field, using an inverted index so only matching rows are scored."""

    def __init__(self, token_docs, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b
        self.document_count = len(token_docs)
        self.lengths = [len(doc) for doc in token_docs]
        self.average_length = sum(self.lengths) / max(self.document_count, 1)
        self.postings = defaultdict(list)  # token -> [(row_index, term_frequency)]
        for row, doc in enumerate(token_docs):
            for token, count in Counter(doc).items():
                self.postings[token].append((row, count))

    def score(self, query_tokens):
        """Return {row_index: score} for rows that contain at least one query token."""
        scores = defaultdict(float)
        for token in set(query_tokens):
            postings = self.postings.get(token)
            if not postings:
                continue
            df = len(postings)
            idf = math.log(1 + (self.document_count - df + 0.5) / (df + 0.5))
            for row, tf in postings:
                denominator = tf + self.k1 * (
                    1 - self.b + self.b * self.lengths[row] / max(self.average_length, 1)
                )
                scores[row] += idf * tf * (self.k1 + 1) / denominator
        return scores


class BM25:
    """Per-field BM25 index over a list of movie dicts."""

    def __init__(self, movies, field_config=None, k1=None, b=None):
        self.movies = movies
        self.field_config = field_config if field_config is not None else load_field_config()
        k1 = INDEX_METHOD_CONFIG["k1"] if k1 is None else k1
        b = INDEX_METHOD_CONFIG["b"] if b is None else b
        self.fields = {}
        for name, cfg in self.field_config.items():
            if not has_method(cfg, "bm25"):
                continue
            docs = [tokenize(field_text(movie, name)) for movie in movies]
            self.fields[name] = {
                "index": BM25Field(docs, k1=k1, b=b),
                "weight": float(cfg.get("weight", 1.0)),
            }

    def _field_scores(self, query):
        tokens = tokenize(query)
        return {name: field["index"].score(tokens) for name, field in self.fields.items()}

    def search(self, query, limit=5):
        """Return [(score, movie)] sorted by weighted field score, highest first."""
        total = defaultdict(float)
        for name, scores in self._field_scores(query).items():
            weight = self.fields[name]["weight"]
            for row, value in scores.items():
                total[row] += weight * value

        ranked = sorted(
            ((score, self.movies[row]) for row, score in total.items() if score > 0),
            key=lambda result: result[0],
            reverse=True,
        )
        return ranked[:limit]

    def explain(self, query):
        """Per-field weight and how many rows each field matched, for printing."""
        per_field = self._field_scores(query)
        matched_any = set()
        fields = {}
        for name, scores in per_field.items():
            matched_any.update(scores)
            fields[name] = {
                "weight": self.fields[name]["weight"],
                "rows_matched": len(scores),
            }
        return {"fields": fields, "rows_with_any_match": len(matched_any)}


def create_index(xml_file=None):
    xml_file = xml_file or project_path("data/movies_dvb-i.xml")
    return BM25(load_movies(xml_file))


__all__ = ["BM25", "create_index", "load_field_config"]