"""Transform the downloaded movie dataset into a simple DVB-I XML catalogue."""

import argparse
import ast
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

from import_data import merge_datasets


def parse_names(value, key="name"):
    """Return names from the dataset's stringified list of dictionaries."""
    try:
        items = ast.literal_eval(value)
        return [item[key] for item in items if item.get(key)]
    except (ValueError, SyntaxError, TypeError):
        return []


def parse_director(value):
    try:
        for member in ast.literal_eval(value):
            if member.get("job") == "Director":
                return member.get("name", "")
    except (ValueError, SyntaxError, TypeError):
        pass
    return ""


def load_dataset(dataset_dir):
    """Load and merge the CSV files downloaded from Kaggle."""
    dataset_dir = Path(dataset_dir)
    metadata = pd.read_csv(dataset_dir / "movies_metadata.csv", low_memory=False)
    credits = pd.read_csv(dataset_dir / "credits.csv")
    keywords = pd.read_csv(dataset_dir / "keywords.csv")
    links = pd.read_csv(dataset_dir / "links.csv")
    ratings = pd.read_csv(dataset_dir / "ratings.csv")
    return merge_datasets(metadata, credits, keywords, links, ratings)


def add_text(parent, tag, value):
    if pd.notna(value) and str(value).strip():
        ET.SubElement(parent, tag).text = str(value).strip()


def transform_to_dvb_i(dataframe, output_file):
    """Write the movie dataframe as a simple DVB-I-style XML catalogue."""
    root = ET.Element("dvb-i", {"version": "1.0"})
    service_list = ET.SubElement(root, "serviceList")
    service = ET.SubElement(service_list, "service", {"id": "movie-catalogue"})
    ET.SubElement(service, "name").text = "Movie Catalogue"
    content_guide = ET.SubElement(service, "contentGuide")

    movies = dataframe.drop_duplicates("id")
    for _, movie in movies.iterrows():
        title = movie.get("title")
        if pd.isna(title) or not str(title).strip():
            continue

        item = ET.SubElement(content_guide, "movie", {"id": str(int(movie["id"]))})
        add_text(item, "title", title)
        add_text(item, "description", movie.get("overview"))
        add_text(item, "releaseDate", movie.get("release_date"))
        add_text(item, "durationMinutes", movie.get("runtime"))
        add_text(item, "rating", movie.get("avg_rating"))
        add_text(item, "ratingCount", movie.get("rating_count"))
        add_text(item, "poster", movie.get("poster_path"))
        add_text(item, "director", parse_director(movie.get("crew", "")))

        genres = ET.SubElement(item, "genres")
        for genre in parse_names(movie.get("genres", "")):
            ET.SubElement(genres, "genre").text = genre

        keywords = ET.SubElement(item, "keywords")
        for keyword in parse_names(movie.get("keywords", "")):
            ET.SubElement(keywords, "keyword").text = keyword

        cast = ET.SubElement(item, "cast")
        for actor in parse_names(movie.get("cast", ""))[:10]:
            ET.SubElement(cast, "actor").text = actor

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(output_file, encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path(__file__).parent.parent / "dataset",
        help="Directory containing the Kaggle CSV files.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).parent.parent / "data" / "bm25" / "movies_dvb-i.xml",
        help="XML file to create.",
    )
    args = parser.parse_args()

    dataframe = load_dataset(args.input_dir)
    transform_to_dvb_i(dataframe, args.output)
    print(f"Wrote {args.output} ({len(dataframe)} source rows).")


if __name__ == "__main__":
    main()