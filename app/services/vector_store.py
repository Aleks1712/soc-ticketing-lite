from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.core.config import settings


class VectorStoreNotConfigured(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _get_index():
    """
    Returns a Pinecone Index instance.

    We intentionally assume the index already exists; creation is a one-time ops step
    (documented in the README).

    Design:
    - We cache the client/index so we don't reconnect per request.
    - We keep Pinecone optional so the app works in "local-only" mode.
    """
    if not settings.pinecone_api_key or not settings.pinecone_index:
        raise VectorStoreNotConfigured(
            "Pinecone is not configured. Set PINECONE_API_KEY and PINECONE_INDEX in .env"
        )

    # Pinecone SDK package name is `pinecone`
    # Ref: https://sdk.pinecone.io/python/index.html
    from pinecone import Pinecone  # type: ignore

    pc = Pinecone(api_key=settings.pinecone_api_key)
    return pc.Index(settings.pinecone_index)


def upsert_ticket_vector(ticket_id: int, vector: list[float]) -> None:
    """
    Upsert one ticket vector by ticket_id.

    We store the vector id as the ticket's integer ID (stringified) so we can
    round-trip: Pinecone match -> SQL lookup -> rich response (title/snippet).
    """
    index = _get_index()
    namespace = settings.pinecone_namespace

    # Newer SDK supports dict objects: {"id": "...", "values": [...]}
    try:
        index.upsert(
            vectors=[{"id": str(ticket_id), "values": vector}],
            namespace=namespace,
        )
        return
    except TypeError:
        # Fallback for older signatures: list[tuple[id, values]]
        index.upsert(
            vectors=[(str(ticket_id), vector)],
            namespace=namespace,
        )


def query_similar(vector: list[float], top_k: int) -> list[dict[str, Any]]:
    """
    Query Pinecone for the top_k most similar vectors.

    Returns a list of {"id": "...", "score": float|None}.
    Caller is responsible for:
    - filtering out "self"
    - turning ids into ints
    - joining to SQL to return human-friendly fields
    """
    index = _get_index()
    namespace = settings.pinecone_namespace

    res = index.query(
        vector=vector,
        top_k=top_k,
        namespace=namespace,
        include_values=False,
        include_metadata=False,
    )

    matches = getattr(res, "matches", None) or res.get("matches", [])
    out: list[dict[str, Any]] = []
    for m in matches:
        mid = getattr(m, "id", None) if not isinstance(m, dict) else m.get("id")
        score = getattr(m, "score", None) if not isinstance(m, dict) else m.get("score")
        if mid is None:
            continue
        out.append({"id": str(mid), "score": float(score) if score is not None else None})
    return out

