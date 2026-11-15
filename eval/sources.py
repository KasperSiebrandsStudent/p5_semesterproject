from pathlib import Path
from xml.etree import ElementTree as ET
from tqdm import tqdm
import yaml

from config import load_yaml, project_path
from retrieval.bm25_core import has_method

SOURCE_CONFIG = load_yaml("sources.yaml")
BASE = project_path(SOURCE_CONFIG["base_dir"])

def load_metadata_mapping():
    """Return the shared field policy used by lexical and dense retrieval."""
    return load_yaml("index_method_settings.yaml").get("search_fields", {})


SOURCES = {
    name: {
        "file": BASE / source["file"],
        "records": source["record_path"],
        "wiring": source["mapping"],
    }
    for name, source in SOURCE_CONFIG["sources"].items()
}


def load_source(name):
    config = SOURCES[name]
    wiring = config["wiring"]
    root = ET.parse(config["file"]).getroot()

    movies = []
    for node in tqdm(root.findall(config["records"]), desc=f"Loading {name}"):
        values = {
            field: " ".join(
                child.text or "" for child in node.findall(path)
            ).strip()
            for field, path in wiring.items()
        }
        values["id"] = node.get("id", "")
        values["uid"] = f"{name}:{values['id']}"
        values["source"] = name
        values["file"] = config["file"].name
        cast_path = wiring.get("cast")
        values["castList"] = (
            [
                child.text
                for child in node.findall(cast_path)
                if child.text
            ]
            if cast_path
            else []
        )
        mapping = load_metadata_mapping()
        text_fields = [
            f for f in ("title", "description", "director", "genres", "keywords", "cast")
            if has_method(mapping.get(f, {}), "bm25")
            or has_method(mapping.get(f, {}), "dense")
        ]
        values["text"] = " ".join(values[field] for field in text_fields)
        movies.append(values)
    return movies
