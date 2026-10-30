# Root orchestrator: builds and runs the experiments.
# faiss: `python orchestrator.py faiss`  -> interactive terminal loop (same steps as bm25)
#        `python orchestrator.py faiss --build --psm1 ... --psm2 ...`  -> (re)build the index, then exit

import argparse
import importlib
import sys
from pathlib import Path

try:
    import kagglehub
except ImportError:
    kagglehub = None

ROOT = Path(__file__).parent
DATASET_DIR = ROOT / "dataset"

EXPERIMENTS = {
    "faiss": {"folder": "faiss_llm", "catalogue": "index.faiss", "evaluate": None},
    "bm25": {"folder": "bm25", "catalogue": "psm1.xml", "evaluate": None},
    "advanced_rag": {"folder": "advanced_rag", "catalogue": "movies_dvb-i.xml", "evaluate": "metrics"},
}


def download_dataset():
    if (DATASET_DIR / "movies_metadata.csv").exists():
        return
    print("Dataset not found. Downloading...")
    DATASET_DIR.mkdir(exist_ok=True)
    kagglehub.dataset_download("rounakbanik/the-movies-dataset", output_dir=str(DATASET_DIR))



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=EXPERIMENTS)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--evaluate", action="store_true")
    parser.add_argument("--psm1", help="Path to psm1.xml", required=False)
    parser.add_argument("--psm2", help="Path to psm2.xml", required=False)
    args, rest = parser.parse_known_args()

    experiment = EXPERIMENTS[args.experiment]
    folder = ROOT / experiment["folder"]

    sys.path.insert(0, str(folder))
    sys.argv = [sys.argv[0]] + rest

    download_dataset()
    if args.build or not (folder / experiment["catalogue"]).exists():
        if args.experiment == "faiss":
            import faiss_llm.ingestion as ingestion
            ingestion.main(args.psm1, args.psm2)
            if not args.evaluate:
                return  # build only; run again without --build to start the chat
        else:
            importlib.import_module("orchestrator").main()

    if args.evaluate:
        if experiment["evaluate"] is None:
            print(f"{args.experiment} has no evaluation yet.")
            return
        importlib.import_module(experiment["evaluate"]).main()
    else:
        if args.experiment == "faiss":
            import faiss_llm.chat as chat
            chat.main()
        else:
            importlib.import_module("orchestrator").main()


if __name__ == "__main__":
    main()