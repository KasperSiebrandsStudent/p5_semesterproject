"""Resolve the XML catalogues used by retrieval; no CSV preparation is needed."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def prepare_catalogs():
    load_dotenv(ROOT / ".env")
    backend = os.getenv("DATA_BACKEND", "local").lower()
    if backend == "minio":
        from data.minio_store import MinioStore
        return MinioStore().download_dataset()
    if backend != "local":
        raise ValueError("DATA_BACKEND must be local or minio")
    directory = Path(os.getenv("CATALOG_DIR", str(ROOT / "data"))).resolve()
    for name in ("psm1.xml", "psm2.xml"):
        if not (directory / name).is_file():
            raise FileNotFoundError(f"Catalogue missing: {directory / name}")
    return directory
