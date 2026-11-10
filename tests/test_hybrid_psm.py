import json
from unittest.mock import patch

import numpy as np
import pytest

from retrieval.dense import BGERetriever, movie_text
from retrieval.bm25 import BM25Search
from models.query_builder import load_template


FIELDS = {"title": {"method": "dense"}, "description": {"method": "dense"}}


class CountingEncoder:
    def __init__(self, *args, **kwargs):
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.append(list(texts))
        return np.array([[1.0, 0.0] for _ in texts], dtype=np.float32)


@pytest.mark.parametrize("change", ["text", "order", "model"])
def test_dense_cache_rejects_changed_input_with_same_record_count(tmp_path, change):
    records = [{"uid": "ard:1", "title": "one"}, {"uid": "ard:2", "title": "two"}]
    cache = tmp_path / "dense.npz"
    BGERetriever(records, encoder=CountingEncoder(), cache_path=cache, field_config=FIELDS).prepare()
    changed = [dict(record) for record in records]
    model = "bge-m3"
    if change == "text":
        changed[0]["title"] = "updated title"
    elif change == "order":
        changed.reverse()
    else:
        model = "different-model"
    encoder = CountingEncoder()
    BGERetriever(changed, encoder=encoder, model_name=model, cache_path=cache, field_config=FIELDS).prepare()
    assert len(encoder.calls) == 1


def test_dense_cache_reuses_identical_input(tmp_path):
    records = [{"uid": "ard:1", "title": "one"}]
    cache = tmp_path / "dense.npz"
    BGERetriever(records, encoder=CountingEncoder(), cache_path=cache, field_config=FIELDS).prepare()
    encoder = CountingEncoder()
    BGERetriever(records, encoder=encoder, cache_path=cache, field_config=FIELDS).prepare()
    assert encoder.calls == []


def test_psm_dense_text_uses_categories_and_excludes_raw():
    text = movie_text({"title": "Nature", "categories": ["Forest", "Birds"],
                       "raw": {"note": "DO_NOT_EMBED"}}, field_config={
                           "title": {"method": "dense"}, "categories": {"method": "dense"}})
    assert text == "Nature Forest Birds"


@pytest.mark.parametrize("dense", [False, True])
def test_psm_hybrid_preserves_source_duration_and_language_filters(tmp_path, monkeypatch, dense):
    def record(provider, identifier, duration, language):
        return {"id": f"{provider}:{identifier}", "source_id": identifier, "source_psm": provider,
                "content_scope": "vod", "recommendation_eligible": True,
                "title": "Nature", "description": "Nature documentary", "categories": ["Nature"],
                "duration_s": duration, "audio_languages": [language]}
    rows = [record("3cat", "cat", 900, "de"), record("ard", "short", 900, "de"),
            record("ard", "long", 4000, "de"), record("ard", "spanish", 900, "es")]
    (tmp_path / "catalogue.jsonl").write_text("\n".join(json.dumps(row) for row in rows))
    (tmp_path / "schema.json").write_text('{}')
    for key, value in {"DATA_BACKEND": "local", "CATALOG_FORMAT": "psm-jsonl",
                       "CATALOG_DIR": str(tmp_path), "INDEX_DIR": str(tmp_path / "indexes")}.items():
        monkeypatch.setenv(key, value)
    with patch('retrieval.dense.OllamaEncoder', side_effect=CountingEncoder) as encoder:
        search = BM25Search(dense=dense)
        template = load_template()
        hits = search.search([(template["query"], "nature"), (template["source"], "ard"),
                              (template["max_duration_minutes"], "30"),
                              (template["audio_language"], "de")])
    assert hits["3cat"] == []
    assert [record["uid"] for _, record in hits["ard"]] == ["ard:short"]
    assert encoder.call_count == (2 if dense else 0)
