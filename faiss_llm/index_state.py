import faiss
import pickle
import os

INDEX_PATH = "faiss_llm/index.faiss"
META_PATH = "faiss_llm/meta.pkl"

def save(index: faiss.IndexFlatIP, meta: list):
    faiss.write_index(index, INDEX_PATH)
    with open(META_PATH, "wb") as f:
        pickle.dump(meta, f)

def load() -> tuple[faiss.IndexFlatIP, list]:
    index = faiss.read_index(INDEX_PATH)
    with open(META_PATH, "rb") as f:
        meta = pickle.load(f)
    return index, meta
