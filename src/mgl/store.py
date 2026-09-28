"""Vector index wrapper around ChromaDB. Holds only what's needed for
similarity search and boundary filtering; full record state lives in
db.py (SQLite) keyed by the same id."""
from __future__ import annotations

from functools import lru_cache

from .config import settings


@lru_cache(maxsize=1)
def _get_client():
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    # Disable anonymized telemetry: the installed posthog version's capture()
    # signature doesn't match what this chromadb version calls it with,
    # which otherwise prints a "Failed to send telemetry event" error to
    # stderr on every client/collection creation (harmless, but noisy).
    return chromadb.PersistentClient(
        path=settings.chroma_dir,
        settings=ChromaSettings(anonymized_telemetry=False),
    )


@lru_cache(maxsize=1)
def _get_collection():
    client = _get_client()
    return client.get_or_create_collection(name="memories", metadata={"hnsw:space": "cosine"})


@lru_cache(maxsize=1)
def _get_embedder():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(settings.embedding_model)


def embed(text: str):
    return _get_embedder().encode([text], normalize_embeddings=True)[0].tolist()


def upsert(record_id: str, text: str, embedding, tenant_id: str, role: str, purpose: str) -> None:
    collection = _get_collection()
    collection.upsert(
        ids=[record_id],
        embeddings=[embedding],
        documents=[text],
        metadatas=[{"tenant_id": tenant_id, "role": role, "purpose": purpose}],
    )


def delete(record_id: str) -> None:
    collection = _get_collection()
    try:
        collection.delete(ids=[record_id])
    except Exception:
        pass


def query(embedding, top_k: int, tenant_id: str | None = None) -> list[dict]:
    """Returns [{id, document, distance, similarity, metadata}, ...]"""
    collection = _get_collection()
    where = {"tenant_id": tenant_id} if tenant_id else None
    count = collection.count()
    if count == 0:
        return []
    result = collection.query(
        query_embeddings=[embedding],
        n_results=min(top_k, count),
        where=where,
    )
    out = []
    ids = result.get("ids", [[]])[0]
    docs = result.get("documents", [[]])[0]
    dists = result.get("distances", [[]])[0]
    metas = result.get("metadatas", [[]])[0]
    for i, doc, dist, meta in zip(ids, docs, dists, metas):
        # chroma cosine space returns distance = 1 - cosine_similarity
        similarity = 1 - dist
        out.append({"id": i, "document": doc, "similarity": similarity, "metadata": meta})
    return out


def all_similarities(embedding, exclude_id: str | None = None, tenant_id: str | None = None) -> list[dict]:
    """Nearest neighbours by cosine similarity, ANN-bounded to
    settings.drift_top_k rather than a full collection scan. When
    exclude_id is set, one extra result is requested first: the excluded
    record is typically its own nearest neighbour (it's already indexed
    under the same embedding), so filtering it out without the extra slot
    would silently return one fewer real neighbour than requested."""
    collection = _get_collection()
    total = collection.count()
    if total == 0:
        return []
    k = settings.drift_top_k
    fetch_k = min(k + 1, total) if exclude_id else min(k, total)
    results = query(embedding, top_k=fetch_k, tenant_id=tenant_id)
    return [r for r in results if r["id"] != exclude_id][:k]
