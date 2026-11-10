"""Versioned XML or normalized PSM JSONL snapshots and run artifacts in MinIO.

No model server or Kaggle download is needed for this command:
    python -m data.minio_store check
    python -m data.minio_store upload-data
    python -m data.minio_store download-data
    python -m data.minio_store upload-results --directory artifacts/run
"""

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from dotenv import load_dotenv
from data.catalogs import catalog_files, catalog_format

ROOT = Path(__file__).resolve().parent.parent
CATALOG_FILES = ("psm1.xml", "psm2.xml")


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dataset_name(value=None):
    name = value if value is not None else os.getenv("MINIO_DATASET", "psm-3cat-ard-v1" if catalog_format() == "psm-jsonl" else "kaggle-v1")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise ValueError("MINIO_DATASET must be a single name, e.g. kaggle-v1")
    return name


class MinioStore:
    def __init__(self):
        # Jenkins environment takes precedence over an optional local .env file.
        load_dotenv(ROOT / ".env")
        endpoint = os.getenv("MINIO_ENDPOINT", "http://172.24.198.42:9000")
        parsed = urlsplit(endpoint)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment
                or parsed.username or parsed.password):
            raise ValueError("MINIO_ENDPOINT must be an http(s) S3 URL without a path or credentials")
        keys = ("MINIO_ACCESS_KEY", "MINIO_SECRET_KEY")
        if any(not os.getenv(key) for key in keys):
            raise ValueError("Set MINIO_ACCESS_KEY and MINIO_SECRET_KEY (Jenkins credential: ebu-minio)")

        from minio import Minio
        import urllib3

        self.bucket = os.getenv("MINIO_BUCKET", "ebu")
        self.endpoint = endpoint.rstrip("/")
        self.client = Minio(
            parsed.netloc,
            access_key=os.environ["MINIO_ACCESS_KEY"],
            secret_key=os.environ["MINIO_SECRET_KEY"],
            secure=parsed.scheme == "https",
            http_client=urllib3.PoolManager(
                timeout=urllib3.Timeout(connect=5, read=60),
                retries=urllib3.Retry(total=2, backoff_factor=0.5),
            ),
        )

    def check(self):
        # Listing the project bucket does not require access to other buckets.
        next(iter(self.client.list_objects(self.bucket, prefix="datasets/")), None)
        print(f"Authenticated access OK: {self.endpoint}/{self.bucket}")

    def _exists(self, key):
        from minio.error import S3Error
        try:
            self.client.stat_object(self.bucket, key)
            return True
        except S3Error as error:
            if error.code in ("NoSuchKey", "NoSuchObject"):
                return False
            raise

    def _put_json(self, key, value):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
            self.client.fput_object(self.bucket, key, str(path), content_type="application/json")

    def publish_dataset(self, directory):
        directory = Path(directory)
        files = {}
        names = catalog_files()
        if catalog_format() == "psm-jsonl":
            from data.psm import read_catalogue
            read_catalogue(directory / "catalogue.jsonl")
        for name in names:
            path = directory / name
            files[name] = {"sha256": sha256(path), "size": path.stat().st_size}
        prefix = f"datasets/{dataset_name()}"
        if self._exists(f"{prefix}/manifest.json"):
            raise ValueError("Dataset already published. Choose a new MINIO_DATASET to publish changes.")
        for name in names:
            self.client.fput_object(self.bucket, f"{prefix}/{name}", str(directory / name),
                                    content_type="application/xml" if name.endswith(".xml") else "application/json")
        # Readers only accept a dataset with a complete, supported manifest.
        self._put_json(f"{prefix}/manifest.json", {
            "schema_version": 1,
            "dataset": dataset_name(),
            "catalog_format": catalog_format(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "files": files,
        })
        print(f"Published dataset: s3://{self.bucket}/{prefix}/")

    def download_dataset(self, cache_root=None, dataset=None):
        name = dataset_name(dataset)
        cache_root = Path(cache_root or ROOT / "data" / "cache")
        cache_root.mkdir(parents=True, exist_ok=True)
        prefix = f"datasets/{name}"
        # Download into an isolated directory, verify, then expose to the caller.
        with tempfile.TemporaryDirectory(dir=cache_root) as temporary:
            temporary = Path(temporary)
            manifest_path = temporary / "manifest.json"
            self.client.fget_object(self.bucket, f"{prefix}/manifest.json", str(manifest_path))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            files = manifest.get("files", {})
            if (manifest.get("schema_version") != 1 or manifest.get("dataset") != name
                    or manifest.get("catalog_format", "movies-xml") != catalog_format()
                    or set(files) != set(catalog_files())):
                raise ValueError("Invalid dataset manifest: catalogue format/files do not match configuration")
            for info in files.values():
                if (not isinstance(info, dict)
                        or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", "")))
                        or not isinstance(info.get("size"), int) or info["size"] < 0):
                    raise ValueError("Invalid checksum or size in dataset manifest")
            fingerprint = hashlib.sha256(manifest_path.read_bytes()).hexdigest()[:20]
            destination = cache_root / name / fingerprint
            for name, info in files.items():
                cached = destination / name
                if (cached.is_file() and cached.stat().st_size == info["size"]
                        and sha256(cached) == info["sha256"]):
                    continue
                path = temporary / name
                self.client.fget_object(self.bucket, f"{prefix}/{name}", str(path))
                if path.stat().st_size != info["size"] or sha256(path) != info["sha256"]:
                    raise ValueError(f"Checksum mismatch: {name}. Dataset was not loaded.")
            destination.mkdir(parents=True, exist_ok=True)
            for name in catalog_files():
                if (temporary / name).exists():
                    (temporary / name).replace(destination / name)
            manifest_path.replace(destination / "manifest.json")
        print(f"Dataset ready: s3://{self.bucket}/{prefix}/")
        return destination

    def upload_results(self, directory, status="complete"):
        directory = Path(directory)
        files = sorted(path for path in directory.rglob("*") if path.is_file() and not path.is_symlink())
        if not files:
            raise ValueError("No result files found")
        # Never collect a whole workspace or .env: only the dedicated run output.
        if any(path.suffix != ".json" for path in files):
            raise ValueError("Run output may contain JSON artifacts only")
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:12]
        prefix = f"runs/{run_id}"
        manifest = {
            "schema_version": 1, "run_id": run_id, "status": status,
            "dataset": dataset_name(), "git_commit": os.getenv("GIT_COMMIT"),
            "build_url": os.getenv("BUILD_URL"), "files": {},
        }
        for path in files:
            name = path.relative_to(directory).as_posix()
            artifact_key = f"artifacts/{name}"
            self.client.fput_object(self.bucket, f"{prefix}/{artifact_key}", str(path),
                                    content_type="application/json")
            manifest["files"][artifact_key] = {"sha256": sha256(path), "size": path.stat().st_size}
        self._put_json(f"{prefix}/manifest.json", manifest)
        print(f"Published run: s3://{self.bucket}/{prefix}/ (status: {status})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "upload-data", "download-data", "upload-results"))
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--status", choices=("complete", "failed"), default="complete")
    args = parser.parse_args()
    store = MinioStore()
    if args.action == "check":
        store.check()
    elif args.action == "upload-data":
        default = ROOT / "data" / "psm" if catalog_format() == "psm-jsonl" else ROOT / "data"
        store.publish_dataset(args.directory or Path(os.getenv("CATALOG_DIR", str(default))))
    elif args.action == "download-data":
        store.download_dataset(args.directory)
    elif args.directory is None:
        parser.error("upload-results requires --directory")
    else:
        store.upload_results(args.directory, args.status)


if __name__ == "__main__":
    main()
