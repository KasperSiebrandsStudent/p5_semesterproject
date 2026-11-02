"""
Download and prepare the dataset for the project.

The function returns a single DataFrame that contains the
combined set of movies.  The caller is responsible for persisting the
DataFrame if desired.
"""

from pathlib import Path

# Import the original helpers.  They live in ``bm25/import_data.py``.
from retrieval.import_data import download_dataset, merge_datasets


def download_and_prepare(dataset_dir=None):
    """Download the dataset and merge synthetic data.

    Parameters
    ----------
    dataset_dir:
        Directory where the original CSV files should live.  If ``None``
        the helper chooses a sensible default.

    Returns
    -------
    A DataFrame containing the merged dataset.
    """
    # ``download_dataset`` returns five individual DataFrames.
    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset(dataset_dir)
    # Merge everything into a single table.
    merged = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)
    return merged


__all__ = ["download_and_prepare"]
