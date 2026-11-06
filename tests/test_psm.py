import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from data.psm import read_catalogue
from models.query_builder import load_template, matches, run_query
from retrieval.bm25 import BM25Search, format_for_llm, verify
from data.minio_store import MinioStore


def record(provider, identifier, **values):
    return dict(id=f"{provider}:mediathek:{identifier}", source_id=identifier, source_psm=provider,
                content_scope="vod", recommendation_eligible=True,
                title="Nature programme", description="Birds forests nature",
                categories=["Filme"], genre=[], duration_s=1200, audio_languages=["de"],
                subtitle_languages=[], age_min=None, programme_url=None,
                availability_status="unknown", availability_evaluated_at="2026-10-29T11:57:58Z",
                raw={"secret_marker": "MUST_NOT_REACH_MODEL"}, provenance=[], **values)


class Trace:
    def step(self, title): pass
    def add(self, **data): pass


class PSMTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.records = [record("3cat", "crid://cat/asset/1"), record("ard", "encodedID")]
        self.path = self.root / "catalogue.jsonl"
        self.path.write_text("\n".join(json.dumps(r) for r in self.records), encoding="utf-8")
        (self.root / "schema.json").write_text('{}')
        self.env = patch.dict(os.environ, {"CATALOG_FORMAT": "psm-jsonl", "DATA_BACKEND": "local",
                    "CATALOG_DIR": str(self.root), "INDEX_DIR": str(self.root / "indexes")})
        self.env.start(); self.addCleanup(self.env.stop)

    def test_full_id_and_unknown_values_survive(self):
        r = read_catalogue(self.path)["3cat"][0]
        self.assertEqual(r["uid"], self.records[0]["id"])
        self.assertIsNone(r["programme_url"])
        self.assertEqual(r["subtitle_languages"], [])
        self.assertEqual(r["raw"], self.records[0]["raw"])

    def test_duplicate_id_is_rejected(self):
        with self.path.open("a") as handle:handle.write("\n" + json.dumps(self.records[0]))
        with self.assertRaises(ValueError):read_catalogue(self.path)

    def test_separate_indexes_search_and_source_filter(self):
        search = BM25Search()
        self.assertEqual(set(search.indexes), {"3cat", "ard"})
        template = load_template()
        results = search.search([(template["query"], "nature"), (template["source"], "ard")])
        self.assertEqual(results["3cat"], [])
        self.assertEqual(results["ard"][0][1]["source_psm"], "ard")

    def test_duration_minutes_and_boundary(self):
        spec = load_template()["max_duration_minutes"]
        self.assertTrue(matches({"duration_s": 1800}, spec, "30"))
        self.assertFalse(matches({"duration_s": 1800.1}, spec, "30"))
        self.assertFalse(matches({"duration_s": None}, spec, "30"))

    def test_language_matches_declared_list_not_metadata_language(self):
        spec = load_template()["audio_language"]
        self.assertTrue(matches({"audio_languages": ["de", "en"]}, spec, "en"))
        self.assertFalse(matches({"audio_languages": [], "metadata_language": "en"}, spec, "en"))

    def test_zero_age_is_known_but_unknown_age_is_not_zero(self):
        spec = load_template()["max_age_rating"]
        self.assertTrue(matches({"age_min": 0}, spec, "0"))
        self.assertFalse(matches({"age_min": None}, spec, "0"))

    def test_filters_only_do_not_require_film_rating(self):
        search = BM25Search()
        results = search.search([(load_template()["source"], "ard")])
        self.assertEqual(len(results["ard"]), 1)

    def test_model_context_excludes_raw_and_preserves_snapshot_caveat_fields(self):
        r = read_catalogue(self.path)["3cat"][0]
        text = format_for_llm([{"movie": r}])
        self.assertNotIn("MUST_NOT_REACH_MODEL", text)
        self.assertIn("availability_evaluated_at", text)
        self.assertIn('"programme_url": null', text)

    def test_long_citations_and_fabricated_ids_are_checked(self):
        r = read_catalogue(self.path)["3cat"][0]
        report = verify(f"Nature programme [{r['uid']}] [ard:fake]", [{"movie": r}], Trace())
        self.assertEqual(report["invalid"], ["ard:fake"])
        self.assertEqual(report["uncited"], [])

    def test_router_retains_programme_filters(self):
        from models.decision import DecisionModel
        router = DecisionModel.__new__(DecisionModel)
        router.template = load_template()
        router._generate = lambda query: 'call:search_db{query:<escape>nature<escape>, max_duration_minutes:<escape>30<escape>, audio_language:<escape>de<escape>}'
        result = router.route("Find programmes under 30 minutes with German audio")
        filled = router.build_filled(result["query"], result["filters"])
        self.assertEqual({spec.tag:value for spec,value in filled if spec.get("mode")!="search"},
                         {"max_duration_minutes":"30", "audio_language":"de"})

    def test_minio_jsonl_round_trip(self):
        from test_minio_integration import ObjectStore
        store = MinioStore.__new__(MinioStore);store.bucket="ebu";store.client=ObjectStore()
        store.publish_dataset(self.root)
        restored = store.download_dataset(self.root / "cache")
        self.assertEqual((restored / "catalogue.jsonl").read_bytes(), self.path.read_bytes())
        self.assertEqual(set(read_catalogue(restored / "catalogue.jsonl")), {"3cat", "ard"})


if __name__ == "__main__":unittest.main()
