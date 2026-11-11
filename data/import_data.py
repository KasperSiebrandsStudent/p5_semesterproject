"""Load, validate, and merge the project's tabular movie data."""

import ast
import os

import kagglehub
import pandas as pd

from config import load_yaml, project_path


DATA_CONFIG = load_yaml("data.yaml")
DATA_FILES = DATA_CONFIG["files"]
SYNTHETIC_FILES = DATA_CONFIG["synthetic_files"]

def download_dataset(dataset_dir=None):
    """Download the source CSV files when needed and load them into DataFrames."""
    if dataset_dir is None:
        dataset_dir = str(project_path(DATA_CONFIG["dataset_dir"]))

    csv_file = os.path.join(dataset_dir, DATA_FILES["metadata"])
    if not os.path.exists(csv_file):
        try:
            kagglehub.dataset_download(
                DATA_CONFIG["kaggle_dataset"],
                output_dir=dataset_dir,
            )
        except Exception as exc:
            raise RuntimeError(
                f"Failed to download dataset with kagglehub: {exc}"
            ) from exc

        if not os.path.exists(csv_file):
            raise FileNotFoundError(
                f"Dataset still missing after download attempt. Expected file: {csv_file}"
            )

    metadata_df = pd.read_csv(csv_file, low_memory=False)
    credits_df = pd.read_csv(os.path.join(dataset_dir, DATA_FILES["credits"]))
    keywords_df = pd.read_csv(os.path.join(dataset_dir, DATA_FILES["keywords"]))
    links_df = pd.read_csv(os.path.join(dataset_dir, DATA_FILES["links"]))
    ratings_df = pd.read_csv(os.path.join(dataset_dir, DATA_FILES["ratings"]))

    synthetic_dir = os.path.join(dataset_dir, DATA_CONFIG["synthetic_dir"])
    if os.path.isdir(synthetic_dir):
        synthetic_metadata = pd.read_csv(
            os.path.join(synthetic_dir, SYNTHETIC_FILES["metadata"])
        )
        synthetic_credits = pd.read_csv(
            os.path.join(synthetic_dir, SYNTHETIC_FILES["credits"])
        )
        synthetic_keywords = pd.read_csv(
            os.path.join(synthetic_dir, SYNTHETIC_FILES["keywords"])
        )
        synthetic_links = pd.read_csv(
            os.path.join(synthetic_dir, SYNTHETIC_FILES["links"])
        )

        synthetic_ids = set(synthetic_metadata["id"])
        if synthetic_metadata["id"].duplicated().any():
            raise ValueError("Duplicate synthetic movie IDs.")
        for frame in [synthetic_credits, synthetic_keywords]:
            if frame["id"].duplicated().any() or set(frame["id"]) != synthetic_ids:
                raise ValueError(
                    "Synthetic credits and keywords must match the movie IDs."
                )
        if (
            synthetic_links["tmdbId"].duplicated().any()
            or set(synthetic_links["tmdbId"]) != synthetic_ids
        ):
            raise ValueError("Synthetic links must match the movie IDs.")

        metadata_df = pd.concat(
            [metadata_df, synthetic_metadata],
            ignore_index=True,
        )
        credits_df = pd.concat([credits_df, synthetic_credits], ignore_index=True)
        keywords_df = pd.concat(
            [keywords_df, synthetic_keywords],
            ignore_index=True,
        )
        links_df = pd.concat([links_df, synthetic_links], ignore_index=True)
        print(
            f"Added {len(synthetic_metadata)} synthetic movies. "
            "No synthetic ratings added."
        )

    return metadata_df, credits_df, keywords_df, links_df, ratings_df


def parse_names(json_like_str, key="name", top_n=None):
    """Extract names from a string containing a Python-literal list."""
    try:
        items = ast.literal_eval(json_like_str)
        names = [item[key] for item in items]
        return names[:top_n] if top_n else names
    except (ValueError, SyntaxError, TypeError, KeyError):
        return []


def get_director(crew_str):
    """Return the director from a string containing crew records."""
    try:
        for member in ast.literal_eval(crew_str):
            if member.get("job") == "Director":
                return member.get("name", "")
    except (ValueError, SyntaxError, TypeError, AttributeError):
        return ""
    return ""


def merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df):
    """Merge movie metadata, credits, keywords, links, and rating statistics."""
    metadata_df = metadata_df.copy()
    metadata_df["id"] = pd.to_numeric(metadata_df["id"], errors="coerce")
    metadata_df = metadata_df.dropna(subset=["id"])
    metadata_df["id"] = metadata_df["id"].astype(int)

    credits_df = credits_df.copy()
    credits_df["id"] = credits_df["id"].astype(int)
    keywords_df = keywords_df.copy()
    keywords_df["id"] = keywords_df["id"].astype(int)

    df = metadata_df.merge(credits_df, on="id", how="left")
    df = df.merge(keywords_df, on="id", how="left")

    links_df = links_df.dropna(subset=["tmdbId"]).copy()
    links_df["tmdbId"] = links_df["tmdbId"].astype(int)

    rating_stats = ratings_df.groupby("movieId")["rating"].agg(
        ["mean", "count"]
    ).reset_index()
    rating_stats = rating_stats.merge(
        links_df[["movieId", "tmdbId"]],
        on="movieId",
        how="left",
    )
    rating_stats = rating_stats.dropna(subset=["tmdbId"])
    rating_stats["tmdbId"] = rating_stats["tmdbId"].astype(int)
    rating_stats = rating_stats.rename(
        columns={
            "tmdbId": "id",
            "mean": "avg_rating",
            "count": "rating_count",
        }
    )

    return df.merge(
        rating_stats[["id", "avg_rating", "rating_count"]],
        on="id",
        how="left",
    )


if __name__ == "__main__":
    print("Downloading datasets...")
    dataframes = download_dataset()
    print("Datasets downloaded. Merging datasets...")
    merged = merge_datasets(*dataframes)
    print("Merged dataset preview:")
    print(merged.head())


__all__ = [
    "download_dataset",
    "get_director",
    "merge_datasets",
    "parse_names",
]
