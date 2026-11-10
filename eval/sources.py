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
        with METADATA_PATH.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}
    # Default mapping if file missing
    return {
        "title": {"method": "bm25"},
        "description": {"method": "bm25"},
        "releaseDate": {"method": "bm25"},
        "rating": {"method": "bm25"},
        "director": {"method": "bm25"},
        "genres": {"method": "bm25"},
        "keywords": {"method": "bm25"},
        "cast": {"method": "bm25"},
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


def load_source(name, file_path=None):
    config = SOURCES[name]
    wiring = config["wiring"]
    file_path = Path(file_path or config["file"])
    root = ET.parse(file_path).getroot()
    mapping = load_metadata_mapping()
    text_fields = []
    for field in ("title", "description", "director", "genres", "keywords", "cast"):
        field_config = mapping.get(field, {})
        if isinstance(field_config, str):
            field_config = {"method": field_config}
        if has_method(field_config, "bm25") or has_method(field_config, "dense"):
            text_fields.append(field)

    movies = []
    for node in tqdm(root.findall(config["records"]), desc=f"Loading {name}"):
        values = {
            field: " ".join(child.text or "" for child in node.findall(path)).strip()
            for field, path in wiring.items()
        }
        values["id"] = node.get("id", "")
        values["uid"] = f"{name}:{values['id']}"
        values["source"] = name
        values["file"] = file_path.name
        values["castList"] = [child.text for child in node.findall(wiring["cast"]) if child.text]
        values["text"] = " ".join(values[field] for field in text_fields)
        movies.append(values)
    return movies
