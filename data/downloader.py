"""Download and prepare the project's tabular movie data."""

from .import_data import download_dataset, merge_datasets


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
    (
        metadata_df,
        credits_df,
        keywords_df,
        links_df,
        ratings_df,
    ) = download_dataset(dataset_dir)
    return merge_datasets(
        metadata_df,
        credits_df,
        keywords_df,
        links_df,
        ratings_df,
    )


__all__ = ["download_and_prepare"]
