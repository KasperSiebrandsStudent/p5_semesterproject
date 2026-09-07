# import libraries



# init dataset


# create a simple RAG model
def create_rag_model():
    # Define the model architecture
    rag_model = {
        "name": "simple_rag",
        "type": "rag",
        "components": [
            {"name": "retriever", "type": "dense"},
            {"name": "generator", "type": "transformer"}
        ]
    }
    return rag_model

# test simple rag model
rag_model = create_rag_model()

print(rag_model)