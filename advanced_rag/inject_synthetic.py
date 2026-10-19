"""Add Peter's 1000 synthetic DAKI movies to the Kaggle data before the catalogue is built."""

from pathlib import Path

import pandas as pd

# the csv files are only kept in one place, in peters folder
SYNTHETIC_DIR = Path(__file__).parent.parent / "bm25_med_syntetisk_data" / "syntetisk_data"


def add_synthetic(metadata_df, credits_df, keywords_df):
    metadata = pd.read_csv(SYNTHETIC_DIR / "movies_metadata_append.csv")
    credits = pd.read_csv(SYNTHETIC_DIR / "credits_append.csv")
    keywords = pd.read_csv(SYNTHETIC_DIR / "keywords_append.csv")

    # the synthetic ids start at 900000001, so they should not be in the kaggle data already
    original_ids = set(pd.to_numeric(metadata_df["id"], errors="coerce").dropna())
    if original_ids.intersection(metadata["id"]):
        raise ValueError("Synthetic movie ids collide with the Kaggle data.")

    metadata_df = pd.concat([metadata_df, metadata], ignore_index=True)
    credits_df = pd.concat([credits_df, credits], ignore_index=True)
    keywords_df = pd.concat([keywords_df, keywords], ignore_index=True)
    print(f"Added {len(metadata)} synthetic movies.")

    return metadata_df, credits_df, keywords_df
