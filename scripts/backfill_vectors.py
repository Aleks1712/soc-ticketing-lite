from __future__ import annotations

"""
Backfill embeddings into Pinecone for all existing tickets in SQLite.

Why this exists:
- In real systems, you often have historical tickets before vector search is added.
- This script lets you "index the past" in one go.
- It also demonstrates how you'd run the heavy batch job on HPC/GPU later, while
  keeping the API itself lightweight.

Usage:
  source .venv/bin/activate
  python -m scripts.backfill_vectors
"""

import sys
from pathlib import Path
from sqlalchemy import select

# Allow running as either:
# - python -m scripts.backfill_vectors  (recommended)
# - python scripts/backfill_vectors.py  (still works)
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.ticket import Ticket
from app.services.embeddings import embed_text
from app.services.vector_store import VectorStoreNotConfigured, upsert_ticket_vector


def main() -> None:
    if not settings.pinecone_api_key or not settings.pinecone_index:
        raise SystemExit(
            "Pinecone is not configured. Set PINECONE_API_KEY and PINECONE_INDEX in .env"
        )

    db = SessionLocal()
    try:
        tickets = list(db.scalars(select(Ticket)).all())
        if not tickets:
            print("No tickets found; nothing to backfill.")
            return

        ok = 0
        for t in tickets:
            text = f"{t.title}\n\n{t.description}"
            vec = embed_text(text)
            upsert_ticket_vector(t.id, vec)
            ok += 1

        print(f"Backfilled {ok} ticket vectors into Pinecone index={settings.pinecone_index!r}.")
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except VectorStoreNotConfigured as e:
        raise SystemExit(str(e))
