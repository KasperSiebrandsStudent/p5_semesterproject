"""The Qdrant database with the programmes, a folder given in config/psm.yaml."""
from qdrant_client import QdrantClient, models

from config import load_yaml, project_path

CONFIG = load_yaml("psm.yaml")


def connect():
    return QdrantClient(path=str(project_path(CONFIG["database"])))


def store(client, programmes, vectors):
    """Replace the collection with these programmes. Point ids are 1, 2, 3..."""
    collection = CONFIG["collection"]
    if client.collection_exists(collection):
        client.delete_collection(collection)
    client.create_collection(collection, vectors_config=models.VectorParams(
        size=len(vectors[0]), distance=models.Distance.COSINE))
    points = [models.PointStruct(id=number, vector=vector.tolist(), payload=programme)
              for number, (programme, vector) in enumerate(zip(programmes, vectors), start=1)]
    for start in range(0, len(points), 256):
        client.upsert(collection, points[start:start + 256])


def read(client, psm):
    """(point id, programme) of one PSM, in the order they were stored."""
    only_this_psm = models.Filter(must=[models.FieldCondition(key="source", match=models.MatchValue(value=psm))])
    points, _ = client.scroll(CONFIG["collection"], scroll_filter=only_this_psm, limit=100000)
    return [(point.id, point.payload) for point in sorted(points, key=lambda point: point.id)]
