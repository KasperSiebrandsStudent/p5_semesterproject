import os
import pandas as pd
import kagglehub
import ast

def download_dataset():
    # the dataset is shared by all experiments and lies in the project root
    dataset_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dataset")
    csv_file = os.path.join(dataset_dir, "movies_metadata.csv")

    # Load synthetic data if present
    synthetic_dir = os.path.join(dataset_dir, "synthetic_data")
    if os.path.isdir(synthetic_dir):
        synthetic_metadata = pd.read_csv(os.path.join(synthetic_dir, "movies_metadata_append.csv"))
        synthetic_credits = pd.read_csv(os.path.join(synthetic_dir, "credits_append.csv"))
        synthetic_keywords = pd.read_csv(os.path.join(synthetic_dir, "keywords_append.csv"))
        synthetic_links = pd.read_csv(os.path.join(synthetic_dir, "links_small_append.csv"))

        # Basic validation similar to synthetic import_data
        synthetic_ids = set(synthetic_metadata["id"])  # Note: synthetic_metadata ids are ints
        if synthetic_metadata["id"].duplicated().any():
            raise ValueError("Duplicate synthetic movie IDs.")
        for frame in [synthetic_credits, synthetic_keywords]:
            if frame["id"].duplicated().any() or set(frame["id"]) != synthetic_ids:
                raise ValueError("Synthetic credits and keywords must match the movie IDs.")
        if synthetic_links["tmdbId"].duplicated().any() or set(synthetic_links["tmdbId"]) != synthetic_ids:
            raise ValueError("Synthetic links must match the movie IDs.")

        # Append synthetic data
        metadata_df = pd.concat([metadata_df, synthetic_metadata], ignore_index=True)
        credits_df = pd.concat([credits_df, synthetic_credits], ignore_index=True)
        keywords_df = pd.concat([keywords_df, synthetic_keywords], ignore_index=True)
        links_df = pd.concat([links_df, synthetic_links], ignore_index=True)
        print(f"Added {len(synthetic_metadata)} synthetic movies. No synthetic ratings added.")

    # Download only if the dataset isn't already present
    if not os.path.exists(csv_file):
        os.makedirs(dataset_dir, exist_ok=True)

        print("Dataset not found. Downloading...")
        kagglehub.dataset_download(
            "rounakbanik/the-movies-dataset",
            output_dir=dataset_dir
        )
    else:
        print("Dataset already exists. Skipping download.")

    metadata_df = pd.read_csv(csv_file, low_memory=False)
    credits_df = pd.read_csv(os.path.join(dataset_dir, "credits.csv"))
    keywords_df = pd.read_csv(os.path.join(dataset_dir, "keywords.csv"))
    links_df = pd.read_csv(os.path.join(dataset_dir, "links.csv"))
    ratings_df = pd.read_csv(os.path.join(dataset_dir, "ratings.csv"))

    return metadata_df, credits_df, keywords_df, links_df, ratings_df

def parse_names(json_like_str, key="name", top_n=None):
    try:
        items = ast.literal_eval(json_like_str)
        names = [i[key] for i in items]
        return names[:top_n] if top_n else names
    except (ValueError, SyntaxError, TypeError):
        return []

def get_director(crew_str):
    try:
        for member in ast.literal_eval(crew_str):
            if member.get("job") == "Director":
                return member["name"]
    except (ValueError, SyntaxError, TypeError):
        pass
    return None

def merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df):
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

    # ratings -> movieId -> tmdbId -> id
    links_df = links_df.dropna(subset=["tmdbId"]).copy()
    links_df["tmdbId"] = links_df["tmdbId"].astype(int)

    rating_stats = ratings_df.groupby("movieId")["rating"].agg(["mean", "count"]).reset_index()
    rating_stats = rating_stats.merge(links_df[["movieId", "tmdbId"]], on="movieId", how="left")
    rating_stats = rating_stats.dropna(subset=["tmdbId"])
    rating_stats["tmdbId"] = rating_stats["tmdbId"].astype(int)
    rating_stats = rating_stats.rename(
        columns={"tmdbId": "id", "mean": "avg_rating", "count": "rating_count"}
    )

    return df.merge(rating_stats[["id", "avg_rating", "rating_count"]], on="id", how="left")


if __name__ == "__main__":

    print("Downloading datasets...")

    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    
    print("Datasets downloaded. Merging datasets...")
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)

    print("Merged dataset preview:")
    
    print(df.head())