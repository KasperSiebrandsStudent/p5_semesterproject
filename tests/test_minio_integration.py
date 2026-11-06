"""Offline integration checks: snapshot integrity, backend selection and index renewal."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from minio.error import S3Error

from data.catalogs import prepare_catalogs
from data.minio_store import CATALOG_FILES, MinioStore

XML = '''<dvb-i><serviceList><service><contentGuide>
<movie id="1"><title>Nature Documentary</title><description>Birds and forests</description>
<rating>4.1</rating><genres><genre>documentary</genre></genres><cast><actor>Jane</actor></cast>
</movie></contentGuide></service></serviceList></dvb-i>'''


class ObjectStore:
    """In-memory transport: exercise the real publication and reader together."""

    def __init__(self):
        self.objects = {}
        self.downloads = []

    def fput_object(self, bucket, key, path, **kwargs):
        self.objects[key] = Path(path).read_bytes()

    def fget_object(self, bucket, key, path):
        self.downloads.append(key)
        if key not in self.objects:
            self.stat_object(bucket, key)
        Path(path).write_bytes(self.objects[key])

    def stat_object(self, bucket, key):
        if key not in self.objects:
            raise S3Error(response=None, code="NoSuchKey", message="missing", resource=key,
                          request_id="test", host_id="test")


class MinioIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.input = self.root / "input"
        self.input.mkdir()
        for name in CATALOG_FILES:
            (self.input / name).write_text(XML, encoding="utf-8")
        self.environment = patch.dict(os.environ, {"MINIO_DATASET": "test-v1"}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.store = MinioStore.__new__(MinioStore)
        self.store.bucket = "ebu"
        self.store.client = ObjectStore()
        self.cache = self.root / "cache"

    def test_round_trip_and_cached_xml_is_not_downloaded_twice(self):
        self.store.publish_dataset(self.input)
        self.assertEqual(list(self.store.client.objects)[-1], "datasets/test-v1/manifest.json")
        directory = self.store.download_dataset(self.cache)
        for name in CATALOG_FILES:
            self.assertEqual((directory / name).read_text(), XML)
        self.store.client.downloads.clear()
        self.assertEqual(directory, self.store.download_dataset(self.cache))
        self.assertEqual(self.store.client.downloads, ["datasets/test-v1/manifest.json"])

    def test_corrupt_remote_xml_is_rejected_before_exposing_dataset(self):
        self.store.publish_dataset(self.input)
        self.store.client.objects["datasets/test-v1/psm2.xml"] = b"corrupt"
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            self.store.download_dataset(self.cache)
        self.assertFalse(list(self.cache.glob("test-v1/*/manifest.json")))

    def test_corrupt_local_cache_is_repaired(self):
        self.store.publish_dataset(self.input)
        directory = self.store.download_dataset(self.cache)
        (directory / "psm1.xml").write_text("corrupt")
        self.store.client.downloads.clear()
        self.store.download_dataset(self.cache)
        self.assertEqual((directory / "psm1.xml").read_text(), XML)
        self.assertIn("datasets/test-v1/psm1.xml", self.store.client.downloads)

    def test_published_snapshot_cannot_be_replaced(self):
        self.store.publish_dataset(self.input)
        before = dict(self.store.client.objects)
        with self.assertRaisesRegex(ValueError, "already published"):
            self.store.publish_dataset(self.input)
        self.assertEqual(before, self.store.client.objects)

    def test_missing_manifest_does_not_fall_back_to_local_data(self):
        with self.assertRaises(S3Error):
            self.store.download_dataset(self.cache)

    def test_manifest_cannot_choose_local_paths(self):
        self.store.publish_dataset(self.input)
        key = "datasets/test-v1/manifest.json"
        manifest = json.loads(self.store.client.objects[key])
        manifest["files"]["../../outside.xml"] = manifest["files"].pop("psm2.xml")
        self.store.client.objects[key] = json.dumps(manifest).encode()
        with self.assertRaisesRegex(ValueError, "Invalid dataset manifest"):
            self.store.download_dataset(self.cache)

    def test_minio_backend_returns_downloaded_directory(self):
        with patch.dict(os.environ, {"DATA_BACKEND": "minio"}):
            with patch("data.minio_store.MinioStore", return_value=self.store):
                with patch.object(self.store, "download_dataset", return_value=self.cache) as download:
                    self.assertEqual(prepare_catalogs(), self.cache)
                    download.assert_called_once()

    def test_local_backend_does_not_need_minio_credentials(self):
        with patch.dict(os.environ, {"CATALOG_DIR": str(self.input)}):
            self.assertEqual(prepare_catalogs(), self.input)

    def test_results_upload_records_failure_and_only_collects_run_output(self):
        output = self.root / "run"
        output.mkdir()
        (output / "trace.json").write_text('{"query": "nature"}')
        self.store.upload_results(output, status="failed")
        manifests = [json.loads(value) for key, value in self.store.client.objects.items()
                     if key.startswith("runs/") and key.endswith("manifest.json")]
        self.assertEqual(len(manifests), 1)
        self.assertEqual(manifests[0]["status"], "failed")
        self.assertEqual(set(manifests[0]["files"]), {"artifacts/trace.json"})

    def test_workspace_files_are_rejected_as_results(self):
        (self.input / ".env").write_text("should never be uploaded")
        with self.assertRaisesRegex(ValueError, "JSON artifacts only"):
            self.store.upload_results(self.input)
        self.assertFalse(self.store.client.objects)

    def test_source_loader_supports_current_short_mapping(self):
        from eval.sources import load_source
        movies = load_source("PSM1", self.input / "psm1.xml")
        self.assertEqual(movies[0]["uid"], "PSM1:1")
        self.assertIn("Nature Documentary", movies[0]["text"])

    def test_changed_xml_invalidates_index(self):
        from retrieval.bm25 import BM25Search
        with patch.dict(os.environ, {"CATALOG_DIR": str(self.input),
                                     "INDEX_DIR": str(self.root / "indexes")}):
            search = BM25Search(sources=["PSM1"])
            self.assertEqual(search.indexes["PSM1"].movies[0]["title"], "Nature Documentary")
            source = self.input / "psm1.xml"
            source.write_text(XML.replace("Nature Documentary", "Ocean Documentary"))
            refreshed = BM25Search(sources=["PSM1"])
            self.assertEqual(refreshed.indexes["PSM1"].movies[0]["title"], "Ocean Documentary")
            self.assertEqual(len(list((self.root / "indexes").glob("PSM1-*.pkl"))), 2)

    def test_changed_field_config_invalidates_index(self):
        from retrieval.bm25 import BM25Search
        with patch.dict(os.environ, {"CATALOG_DIR": str(self.input),
                                     "INDEX_DIR": str(self.root / "indexes")}):
            BM25Search(sources=["PSM1"])
            # Alter the hash seen for config without modifying repository files.
            from data.minio_store import sha256
            def different_hash(path):
                return "0" * 64 if path.name == "search_fields.yaml" else sha256(path)
            with patch("retrieval.bm25.sha256", side_effect=different_hash):
                BM25Search(sources=["PSM1"])
            self.assertEqual(len(list((self.root / "indexes").glob("PSM1-*.pkl"))), 2)


if __name__ == "__main__":
    unittest.main()
