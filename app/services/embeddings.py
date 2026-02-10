from __future__ import annotations

from functools import lru_cache

from sentence_transformers import SentenceTransformer

from app.core.config import settings


@lru_cache(maxsize=1)
def _get_model() -> SentenceTransformer:
    """
    Lazy-load the embedding model.

    Why:
    - Keeps app startup fast (no model download/load unless needed)
    - Makes CRUD usable without Pinecone configured
    """
    return SentenceTransformer(settings.embedding_model)


def embed_text(text: str) -> list[float]:
    """
    Returns a normalized embedding vector (cosine-ready).

    We normalize so that cosine similarity behaves well and we can use
    Pinecone's `cosine` metric directly.
    """
    model = _get_model()
    vec = model.encode([text], normalize_embeddings=True)[0]
    return vec.tolist()

