from pathlib import Path
from xml.etree import ElementTree as ET
from tqdm import tqdm
import yaml

from config import load_yaml, project_path
from retrieval.bm25_core import has_method

SOURCE_CONFIG = load_yaml("sources.yaml")
BASE = project_path(SOURCE_CONFIG["base_dir"])

def load_metadata_mapping():
    return load_yaml("dense.yaml").get("metadata", {})


SOURCES = {
    name: {
        "file": BASE / source["file"],
        "records": source["record_path"],
        "wiring": source["mapping"],
    }
    for name, source in SOURCE_CONFIG["sources"].items()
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
            field: " ".join(
                child.text or "" for child in node.findall(path)
            ).strip()
            for field, path in wiring.items()
        }
        values["id"] = node.get("id", "")
        values["uid"] = f"{name}:{values['id']}"
        values["source"] = name
        values["file"] = file_path.name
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
        values["text"] = " ".join(values.get(field, "") for field in text_fields)
        movies.append(values)
    return movies
