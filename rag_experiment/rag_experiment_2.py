#libaires 

from sentence_transformers import SentenceTransformer
import chromadb

# other files
from dataset import download_dataset
from llm import start_llm, ask_llm

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
MAX_MOVIES = 5000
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
    # a movie without a title or an overview has no text to search in
    df = df.dropna(subset=["title", "overview"]).head(MAX_MOVIES)

    extracted_text = []
    for title, overview in zip(df["title"], df["overview"]):
        extracted_text.append(title + ". " + overview)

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
    vector_db.add(ids=ids, documents=chunks, embeddings=embeddings.tolist())

    return vector_db

def search(vector_db, model, query, n_results=10):
    query_embedding = model.encode(query)
    results = vector_db.query(
        query_embeddings=[query_embedding.tolist()],
        n_results=n_results
    )

    return results["documents"][0]

def build_prompt(query, results):
    # the movies found by the search become the context for the llm
    context = ""
    for text in results:
        context = context + "- " + text + "\n"

    prompt = (
        "You are a movie assistant. Use only the movies listed below.\n"
        "Describe the ones that fit the question and say why they fit.\n"
        "If none of them fit, say so.\n\n"
        "Movies:\n" + context + "\n"
        "Question: " + query
    )

    return prompt


if __name__ == "__main__":
    
    print("experiment 2 now running")

    df = download_dataset()

    # same pipeline as experiment 1, the llm answers on top of the results
    start_llm()
    model = load_model()
    vector_db = open_vector_database()

    # the database is saved on disk, so we only build it the first time
    if vector_db.count() == 0:
        extracted_text = extract_text(df)
        cleaned_text = clean(extracted_text)
        chunks = chunk(cleaned_text)
        embeddings = embed_chunks(model, chunks)
        vector_db = create_vector_database(chunks, embeddings)

    print("vector database holds", vector_db.count(), "chunks")

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        results = search(vector_db, model, query)
        prompt = build_prompt(query, results)
        ask_llm(prompt, think_effort=False)

