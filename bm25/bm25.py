"""Small BM25 search engine for the generated DVB-I movie catalogue."""

import math
import re
from pathlib import Path
from xml.etree import ElementTree as ET


TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def tokenize(text):
    return TOKEN_RE.findall(str(text).lower())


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
        values["text"] = " ".join(
            values[field]
            for field in ("title", "description", "director", "genres", "keywords", "cast")
        )
        movies.append(values)
    return movies


class BM25:
    def __init__(self, movies, k1=1.5, b=0.75):
        self.movies = movies
        self.k1 = k1
        self.b = b
        self.documents = [tokenize(movie["text"]) for movie in movies]
        self.average_length = sum(map(len, self.documents)) / max(len(self.documents), 1)
        self.document_frequencies = {}
        for document in self.documents:
            for token in set(document):
                self.document_frequencies[token] = self.document_frequencies.get(token, 0) + 1

    def search(self, query, limit=5):
        query_tokens = tokenize(query)
        scores = []
        document_count = len(self.documents)

        for index, document in enumerate(self.documents):
            frequencies = {}
            for token in document:
                frequencies[token] = frequencies.get(token, 0) + 1

            score = 0.0
            length = len(document)
            for token in query_tokens:
                if token not in frequencies:
                    continue
                document_frequency = self.document_frequencies[token]
                idf = math.log(1 + (document_count - document_frequency + 0.5)
                               / (document_frequency + 0.5))
                term_frequency = frequencies[token]
                denominator = term_frequency + self.k1 * (
                    1 - self.b + self.b * length / max(self.average_length, 1)
                )
                score += idf * term_frequency * (self.k1 + 1) / denominator

            if score > 0:
                scores.append((score, self.movies[index]))

        scores.sort(key=lambda result: result[0], reverse=True)
        return scores[:limit]


def create_index(xml_file=None):
    xml_file = xml_file or Path(__file__).parent.parent / "data" / "bm25" / "movies_dvb-i.xml"
    return BM25(load_movies(xml_file))