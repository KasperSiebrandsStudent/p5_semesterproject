import os
import pandas as pd
import kagglehub

def download_dataset():
    dataset_dir = "./dataset"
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

    # Load the local CSV
    df = pd.read_csv(csv_file)

    #print("First 5 records:")
    #print(df.head())

    return df