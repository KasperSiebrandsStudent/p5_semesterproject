from pathlib import Path
from xml.etree import ElementTree as ET
from tqdm import tqdm
import yaml

from retrieval.bm25_core import has_method

BASE = Path(__file__).parent.parent / "data"

# Load metadata mapping
METADATA_PATH = Path(__file__).parent.parent / "retrieval" / "metadata_mapping.yaml"


def load_metadata_mapping():
    if METADATA_PATH.exists():
        return yaml.safe_load(METADATA_PATH.open("r", encoding="utf-8")) or {}
    # Default mapping if file missing
    return {
        field: {"method": "bm25"}
        for field in (
            "title",
            "description",
            "releaseDate",
            "rating",
            "director",
            "genres",
            "keywords",
            "cast",
        )
    }


STANDARD_WIRING = {
    "title": "title",
    "description": "description",
    "releaseDate": "releaseDate",
    "rating": "rating",
    "director": "director",
    "genres": "genres/genre",
    "keywords": "keywords/keyword",
    "cast": "cast/actor",
}

RECORD_PATH = "./serviceList/service/contentGuide/movie"

SOURCES = {
    "PSM1": {"file": BASE / "psm1.xml", "records": RECORD_PATH, "wiring": STANDARD_WIRING},
    "PSM2": {"file": BASE / "psm2.xml", "records": RECORD_PATH, "wiring": STANDARD_WIRING},
}


def load_source(name):
    config = SOURCES[name]
    wiring = config["wiring"]
    root = ET.parse(config["file"]).getroot()

    movies = []
    for node in tqdm(root.findall(config["records"]), desc=f"Loading {name}"):
        values = {
            field: " ".join(child.text or "" for child in node.findall(path)).strip()
            for field, path in wiring.items()
        }
        values["id"] = node.get("id", "")
        values["uid"] = f"{name}:{values['id']}"
        values["source"] = name
        values["file"] = config["file"].name
        values["castList"] = [child.text for child in node.findall(wiring["cast"]) if child.text]
        mapping = load_metadata_mapping()
        text_fields = [
            f for f in ("title", "description", "director", "genres", "keywords", "cast")
            if has_method(mapping.get(f, {}), "bm25")
            or has_method(mapping.get(f, {}), "dense")
        ]
        values["text"] = " ".join(values[field] for field in text_fields)
        movies.append(values)
    return movies
