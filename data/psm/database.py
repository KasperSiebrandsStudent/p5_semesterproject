"""The Qdrant database with the programmes, a folder given in config/psm.yaml."""
from qdrant_client import QdrantClient, models

from config import load_yaml, project_path

CONFIG = load_yaml("psm.yaml")


def connect():
    return QdrantClient(path=str(project_path(CONFIG["database"])))


def update(client, programmes, vectors, gone):
    """Add the new programmes after the highest point id and delete the point ids in gone.

    A programme keeps its point id as long as it is in the catalogue, so ARD:12 is
    the same programme every day.
    """
    collection = CONFIG["collection"]
    if not client.collection_exists(collection):
        if not programmes:
            return
        client.create_collection(collection, vectors_config=models.VectorParams(
            size=len(vectors[0]), distance=models.Distance.COSINE))
    first = max((point.id for point in read(client)), default=0) + 1
    if gone:
        client.delete(collection, points_selector=models.PointIdsList(points=gone))
    points = [models.PointStruct(id=number, vector=vector.tolist(), payload=programme)
              for number, (programme, vector) in enumerate(zip(programmes, vectors), start=first)]
    for start in range(0, len(points), 256):
        client.upsert(collection, points[start:start + 256])


def read(client, psm=None, vectors=False):
    """The points of one PSM (or all), in the order they were stored."""
    if not client.collection_exists(CONFIG["collection"]):
        return []
    only_this_psm = None
    if psm:
        only_this_psm = models.Filter(must=[models.FieldCondition(key="source", match=models.MatchValue(value=psm))])
    points, _ = client.scroll(CONFIG["collection"], scroll_filter=only_this_psm, limit=1000000, with_vectors=vectors)
    return sorted(points, key=lambda point: point.id)
