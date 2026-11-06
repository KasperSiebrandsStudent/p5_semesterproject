"""Resolve the XML catalogues used by retrieval; no CSV preparation is needed."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def catalog_format():
    load_dotenv(ROOT / ".env")
    value = os.getenv("CATALOG_FORMAT", "movies-xml")
    if value not in ("movies-xml", "psm-jsonl"):
        raise ValueError("CATALOG_FORMAT must be movies-xml or psm-jsonl")
    return value


def catalog_files():
    return ("catalogue.jsonl", "schema.json") if catalog_format() == "psm-jsonl" else ("psm1.xml", "psm2.xml")


def prepare_catalogs():
    load_dotenv(ROOT / ".env")
    backend = os.getenv("DATA_BACKEND", "local").lower()
    if backend == "minio":
        from data.minio_store import MinioStore
        return MinioStore().download_dataset()
    if backend != "local":
        raise ValueError("DATA_BACKEND must be local or minio")
    default = ROOT / "data" / "psm" if catalog_format() == "psm-jsonl" else ROOT / "data"
    directory = Path(os.getenv("CATALOG_DIR", str(default))).resolve()
    for name in catalog_files():
        if not (directory / name).is_file():
            raise FileNotFoundError(f"Catalogue missing: {directory / name}")
    return directory
