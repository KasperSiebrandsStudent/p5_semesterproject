#libaires 

from sentence_transformers import SentenceTransformer

# other files
from dataset import download_dataset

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
    extracted_text = "test"

    return extracted_text

def clean(extracted_text):
    cleaned_text = "test"
    return cleaned_text

def chunk(cleaned_text):
    chunks = ["test"]
    return chunks

def embed_chunks(chunks):
    model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2", device="cpu")
    embeddings = model.encode(chunks, show_progress_bar=True)
    print(embeddings)
    return embeddings

def create_vector_database(embeddings):
    vector_db = "test"
    return vector_db


if __name__ == "__main__":

    # 1. load dataset
    print("starting to download dataset")
    df = download_dataset()

    # 2. extract text
    print("starting to extract text")
    extracted_text = extract_text(df)

    # 3. clean text
    print("starting to clean text")
    cleaned_text = clean(extracted_text)

    # 4. chunk text
    print("starting to chunk text")
    chunks = chunk(cleaned_text)

    # 5. embed chunks
    print("starting to embed chunks")
    embeddings = embed_chunks(chunks)

    # 6. create vector database
    #vector_db = create_vector_database(embeddings)

