import pandas as pd
import time
import faiss
from pathlib import Path
from sentence_transformers import SentenceTransformer
from .index_state import save
import xml.etree.ElementTree as ET

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

DEVICE = "cpu"

# The XML files contain no URL, so we link to the TMDB page built from the movie id.
SOURCE_URL_TEMPLATE = "https://www.themoviedb.org/movie/{id}"


def parse_xml(path: str) -> pd.DataFrame:
    file_name = Path(path).name
    root = ET.parse(path).getroot()
    records = []
    for service in root.findall("./serviceList/service"):
        psm = service.get("id", "")                # e.g. "psm1"
        broadcaster = service.findtext("name", "")  # e.g. "PSM 1"
        for movie in service.findall("contentGuide/movie"):
            movie_id = movie.get("id", "")
            title = movie.findtext("title", "")
            description = movie.findtext("description", "")
            director = movie.findtext("director", "")
            genres = " ".join(g.text or "" for g in movie.findall("genres/genre"))
            keywords = " ".join(k.text or "" for k in movie.findall("keywords/keyword"))
            actors = [c.text or "" for c in movie.findall("cast/actor")]
            cast = " ".join(actors)
            records.append(
                {
                    "id": movie_id,
                    "uid": f"{psm.upper()}:{movie_id}",  # citation id, e.g. PSM1:862
                    "title": title,
                    "description": description,
                    "releaseDate": movie.findtext("releaseDate", ""),
                    "rating": movie.findtext("rating", ""),
                    "director": director,
                    "genres": genres,
                    "keywords": keywords,
                    "cast": cast,
                    "castList": actors,
                    # This is the exact text that gets embedded - do not change its order.
                    "text": " ".join([title, description, director, genres, keywords, cast]),
                    "psm": psm,
                    "broadcaster": broadcaster,
                    "source_url": SOURCE_URL_TEMPLATE.format(id=movie_id),
                    "file": file_name,
                }
            )
    return pd.DataFrame(records)


def load_sources(psm1_path: str, psm2_path: str) -> pd.DataFrame:
    df1 = parse_xml(psm1_path)
    df2 = parse_xml(psm2_path)
    return pd.concat([df1, df2], ignore_index=True)


def embed_texts(texts):
    model = SentenceTransformer(EMBEDDING_MODEL, device=DEVICE)
    # show_progress_bar=True makes sentence-transformers display its own tqdm bar
    return model.encode(texts, batch_size=64, show_progress_bar=True)


def build_index(embeddings):
    dim = embeddings.shape[1]
    index = faiss.IndexFlatIP(dim)
    index.add(embeddings)
    return index


def main(psm1_path, psm2_path):
    start = time.time()
    df = load_sources(psm1_path, psm2_path)
    print(f"Loaded {len(df)} records in {time.time()-start:.2f}s")

    start = time.time()
    vecs = embed_texts(df["text"].tolist())
    print(f"Embedded vectors in {time.time()-start:.2f}s; dim={vecs.shape[1]}")

    start = time.time()
    index = build_index(vecs)
    print(f"Built index in {time.time()-start:.2f}s")

    meta = df.to_dict(orient="records")
    save(index, meta)
    print("Saved index and metadata")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--psm1", required=True)
    parser.add_argument("--psm2", required=True)
    args = parser.parse_args()
    main(args.psm1, args.psm2)