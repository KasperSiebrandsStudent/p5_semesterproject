#libaires 

from sentence_transformers import SentenceTransformer
import chromadb
import pandas as pd

# other files
from dataset import download_dataset, parse_names, get_director, merge_datasets

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
MAX_MOVIES = 5000
ADD_BATCH_SIZE = 4000
CHUNK_SIZE = 120
DB_PATH = "./chroma_db"
COLLECTION = "movies"

""""
Documents
   ↓
Load / extract text
   ↓
Clean
   ↓
Chunk
   ↓
Embedding model
   ↓
Vector database

"""


def extract_text(df):
    df = df.dropna(subset=["title", "overview"]).head(MAX_MOVIES)

    extracted_text = []
    for _, row in df.iterrows():
        parts = [f"{row['title']}.", str(row["overview"])]

        genres = parse_names(row.get("genres", "[]"))
        if genres:
            parts.append("Genres: " + ", ".join(genres) + ".")

        cast = parse_names(row.get("cast", "[]"), top_n=5)
        if cast:
            parts.append("Cast: " + ", ".join(cast) + ".")

        director = get_director(row.get("crew", "[]"))
        if director:
            parts.append(f"Director: {director}.")

        keywords = parse_names(row.get("keywords", "[]"), top_n=10)
        if keywords:
            parts.append("Keywords: " + ", ".join(keywords) + ".")

        if pd.notna(row.get("release_date")):
            parts.append(f"Release date: {row['release_date']}.")

        if pd.notna(row.get("avg_rating")):
            parts.append(
                f"Average rating: {row['avg_rating']:.1f}/5 from {int(row['rating_count'])} ratings."
            )

        extracted_text.append(" ".join(parts))

    return extracted_text

def clean(extracted_text):
    cleaned_text = []
    for text in extracted_text:
        # collapse line breaks and double spaces into single spaces
        cleaned_text.append(" ".join(str(text).split()))

    return cleaned_text

def chunk(cleaned_text):
    # most overviews are shorter than CHUNK_SIZE and stay in one piece
    chunks = []
    for text in cleaned_text:
        words = text.split()
        for i in range(0, len(words), CHUNK_SIZE):
            chunks.append(" ".join(words[i:i + CHUNK_SIZE]))

    return chunks

def load_model():
    return SentenceTransformer(MODEL_NAME, device="cpu")

def embed_chunks(model, chunks):
    embeddings = model.encode(chunks, show_progress_bar=True)
    return embeddings

def open_vector_database():
    # PersistentClient writes to disk, so the database survives a restart
    client = chromadb.PersistentClient(path=DB_PATH)
    return client.get_or_create_collection(COLLECTION)

def create_vector_database(chunks, embeddings):
    vector_db = open_vector_database()
    ids = [str(i) for i in range(len(chunks))]

    for i in range(0, len(chunks), ADD_BATCH_SIZE):
        vector_db.add(
            ids=ids[i:i + ADD_BATCH_SIZE],
            documents=chunks[i:i + ADD_BATCH_SIZE],
            embeddings=embeddings[i:i + ADD_BATCH_SIZE].tolist(),
        )

    return vector_db


def construct_rag(model, df):
    vector_db = open_vector_database()
    if vector_db.count() > 0:
        return vector_db

    extracted_text = extract_text(df)
    cleaned_text = clean(extracted_text)
    chunks = chunk(cleaned_text)
    embeddings = embed_chunks(model, chunks)
    vector_db = create_vector_database(chunks, embeddings)

    return vector_db

