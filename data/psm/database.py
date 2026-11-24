"""The Qdrant database with the programmes, a folder given in config/psm.yaml."""
from qdrant_client import QdrantClient, models
from datetime import datetime, timezone

from config import load_yaml, project_path
from data.psm.ebucoreplus import PROFILE, editorial_object

CONFIG = load_yaml("psm.yaml")


def connect():
    return QdrantClient(path=str(project_path(CONFIG["database"])))


def update(client, programmes, vectors, gone):
    """Add catalog programmes and refresh live slots, then delete points in gone.

    Catalog programmes keep their point ids. Live records reuse a stable UID per
    channel and now/next slot so each build replaces the schedule instead of
    accumulating old airings. Existing catalogue payloads get the metadata
    profile in place, keeping their vectors.
    """
    collection = CONFIG["collection"]
    if not client.collection_exists(collection):
        if not programmes:
            return
        client.create_collection(collection, vectors_config=models.VectorParams(
            size=len(vectors[0]), distance=models.Distance.COSINE))
    existing = read(client)
    first = max((point.id for point in existing), default=0) + 1
    live_point_ids = {
        point.payload.get("uid"): point.id
        for point in existing
        if point.payload.get("live") and point.payload.get("uid")
    }
    previous = {(point.payload.get("source"), point.payload.get("id")): point.payload
                for point in existing if not point.payload.get("live")}
    inserted_at = datetime.now(timezone.utc).isoformat()
    if gone:
        client.delete(collection, points_selector=models.PointIdsList(points=gone))
    removed = set(gone)
    payloads = []
    for point in existing:
        if point.id in removed or point.payload.get("live"):
            continue
        if point.payload.get("ebucoreplus_version") != PROFILE["version"]:
            payloads.append(models.SetPayloadOperation(set_payload=models.SetPayload(
                points=[point.id], payload=ebucoreplus_payload(point.payload),
            )))
    for start in range(0, len(payloads), 256):
        client.batch_update_points(collection, payloads[start:start + 256])
    points = []
    next_id = first
    for programme, vector in zip(programmes, vectors):
        point_id = live_point_ids.get(programme.get("uid")) if programme.get("live") else None
        if point_id is None:
            point_id = next_id
            next_id += 1
        if programme.get("live"):
            payload = programme
        else:
            key = (programme.get("source"), programme.get("id"))
            added_at = previous[key].get("added_to_db") if key in previous else inserted_at
            payload = {**programme, "added_to_db": added_at, **ebucoreplus_payload(programme)}
        points.append(models.PointStruct(id=point_id, vector=vector.tolist(), payload=payload))
    for start in range(0, len(points), 256):
        client.upsert(collection, points[start:start + 256])


def ebucoreplus_payload(programme):
    return {"ebucoreplus": editorial_object(programme), "ebucoreplus_version": PROFILE["version"]}


def read(client, psm=None, vectors=False):
    """The points of one PSM (or all), in the order they were stored."""
    if not client.collection_exists(CONFIG["collection"]):
        return []
    only_this_psm = None
    if psm:
        only_this_psm = models.Filter(must=[models.FieldCondition(key="source", match=models.MatchValue(value=psm))])
    points, _ = client.scroll(CONFIG["collection"], scroll_filter=only_this_psm, limit=1000000, with_vectors=vectors)
    return sorted(points, key=lambda point: point.id)
