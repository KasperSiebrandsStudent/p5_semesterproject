#libaires 

# other files
from dataset import download_dataset, merge_datasets
from build_rag import construct_rag, load_model
from rag_helper import search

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


if __name__ == "__main__":

    print("experiment 1 now running")

    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)
    
    # the pipeline from rag.py, no llm in this experiment
    model = load_model()
    vector_db = construct_rag(model, df)
    print("vector database holds", vector_db.count(), "chunks")

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        for text in search(vector_db, model, query):
            print("-", text[:120])

