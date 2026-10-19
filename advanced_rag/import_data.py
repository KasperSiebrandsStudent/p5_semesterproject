import os
import pandas as pd
import kagglehub
import ast

def download_dataset():
    # the dataset is shared by all experiments and lies in the project root
    dataset_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dataset")
    csv_file = os.path.join(dataset_dir, "movies_metadata.csv")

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

    return metadata_df, credits_df, keywords_df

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

def merge_datasets(metadata_df, credits_df, keywords_df):
    metadata_df = metadata_df.copy()
    metadata_df["id"] = pd.to_numeric(metadata_df["id"], errors="coerce")
    metadata_df = metadata_df.dropna(subset=["id"])
    metadata_df["id"] = metadata_df["id"].astype(int)

    credits_df = credits_df.copy()
    credits_df["id"] = credits_df["id"].astype(int)
    keywords_df = keywords_df.copy()
    keywords_df["id"] = keywords_df["id"].astype(int)

    df = metadata_df.merge(credits_df, on="id", how="left")
    return df.merge(keywords_df, on="id", how="left")


if __name__ == "__main__":

    print("Downloading datasets...")

    metadata_df, credits_df, keywords_df = download_dataset()
    
    print("Datasets downloaded. Merging datasets...")
    df = merge_datasets(metadata_df, credits_df, keywords_df)

    print("Merged dataset preview:")
    
    print(df.head())