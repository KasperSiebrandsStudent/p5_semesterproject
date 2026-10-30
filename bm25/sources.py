from pathlib import Path
from xml.etree import ElementTree as ET

BASE = Path(__file__).parent.parent / "data" / "bm25"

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
    for node in root.findall(config["records"]):
        values = {
            field: " ".join(child.text or "" for child in node.findall(path)).strip()
            for field, path in wiring.items()
        }
        values["id"] = node.get("id", "")
        values["uid"] = f"{name}:{values['id']}"
        values["source"] = name
        values["file"] = config["file"].name
        values["castList"] = [child.text for child in node.findall(wiring["cast"]) if child.text]
        values["text"] = " ".join(
            values[field]
            for field in ("title", "description", "director", "genres", "keywords", "cast")
        )
        movies.append(values)
    return movies