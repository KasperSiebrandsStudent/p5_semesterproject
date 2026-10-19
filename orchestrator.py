"""Run one of the experiments from the project root.

python orchestrator.py advanced_rag             start the search
python orchestrator.py advanced_rag --build     build the catalogue again first
python orchestrator.py advanced_rag --evaluate  run the evaluation of the experiment

other arguments are passed on, e.g. python orchestrator.py bm25_syntetisk --evaluate --retrieval-only
"""

import argparse
import importlib
import sys
from pathlib import Path

import kagglehub

ROOT = Path(__file__).parent
DATASET_DIR = ROOT / "dataset"

# experiment name -> folder, the catalogue file the search reads and the script that evaluates it
EXPERIMENTS = {
    "bm25": {"folder": "bm25", "catalogue": "psm1.xml", "evaluate": None},
    "bm25_syntetisk": {"folder": "bm25_med_syntetisk_data", "catalogue": "movies_dvb-i.xml", "evaluate": "evaluate"},
    "advanced_rag": {"folder": "advanced_rag", "catalogue": "movies_dvb-i.xml", "evaluate": "metrics"},
}


def download_dataset():
    # the kaggle data is only downloaded once and shared by all experiments
    if (DATASET_DIR / "movies_metadata.csv").exists():
        return
    print("Dataset not found. Downloading...")
    DATASET_DIR.mkdir(exist_ok=True)
    kagglehub.dataset_download("rounakbanik/the-movies-dataset", output_dir=str(DATASET_DIR))


def build_catalogue(name, folder):
    transform = importlib.import_module("transform_to_dvbi")
    dataframe = transform.load_dataset(DATASET_DIR)
    transform.transform_to_dvb_i(dataframe, folder / "movies_dvb-i.xml")
    print(f"Wrote {folder / 'movies_dvb-i.xml'}")

    # bm25 searches two psm sources, so the catalogue is split in two
    if name == "bm25":
        split = importlib.import_module("split_catalogue")
        for part in range(split.PARTS):
            split.write_part(part)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("experiment", choices=EXPERIMENTS)
    parser.add_argument("--build", action="store_true", help="build the DVB-I catalogue again")
    parser.add_argument("--evaluate", action="store_true", help="run the evaluation instead of the search")
    args, rest = parser.parse_known_args()

    experiment = EXPERIMENTS[args.experiment]
    folder = ROOT / experiment["folder"]

    # the experiment folder goes first on the path, so its own bm25.py, llm.py and so on are imported
    sys.path.insert(0, str(folder))
    sys.argv = [sys.argv[0]] + rest

    download_dataset()
    if args.build or not (folder / experiment["catalogue"]).exists():
        build_catalogue(args.experiment, folder)

    if args.evaluate:
        if experiment["evaluate"] is None:
            print(f"{args.experiment} has no evaluation yet.")
            return
        importlib.import_module(experiment["evaluate"]).main()
    else:
        importlib.import_module("orchestrator").main()


if __name__ == "__main__":
    main()
