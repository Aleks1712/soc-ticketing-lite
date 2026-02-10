from __future__ import annotations

from datetime import datetime
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.ticket import Ticket
from app.services.embeddings import embed_text
from app.services.vector_store import (
    VectorStoreNotConfigured,
    query_similar,
    upsert_ticket_vector,
)
from app.services.hf_inference import HuggingFaceNotConfigured, generate_text
from app.services.mitre_attack import extract_iocs, suggest_techniques

router = APIRouter(prefix="/tickets", tags=["tickets"])

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

class TicketCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=10)
    severity: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    source: str = Field(default="manual", pattern="^(manual|siem|honeypot)$")

class TicketUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=200)
    description: Optional[str] = Field(default=None, min_length=10)
    severity: Optional[str] = Field(default=None, pattern="^(low|medium|high|critical)$")
    status: Optional[str] = Field(default=None, pattern="^(open|in_progress|closed)$")
    source: Optional[str] = Field(default=None, pattern="^(manual|siem|honeypot)$")

class TicketOut(BaseModel):
    id: int
    title: str
    description: str
    severity: str
    status: str
    source: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class SimilarTicketOut(BaseModel):
    id: int
    score: float | None = None
    title: str
    severity: str
    status: str
    source: str
    snippet: str
    created_at: datetime
    updated_at: datetime

class MitreTechniqueOut(BaseModel):
    technique_id: str
    name: str
    tactics: list[str]
    url: str
    confidence: str
    rationale: str

class EnrichmentOut(BaseModel):
    ticket_id: int
    iocs: dict[str, list[str]]
    mitre: list[MitreTechniqueOut]

class SuggestedResponseOut(BaseModel):
    ticket_id: int
    model: str
    similar_used: int
    mitre_techniques: list[MitreTechniqueOut]
    suggested_response: str

def _fetch_similar_ticket_rows(
    *,
    ticket: Ticket,
    ticket_id: int,
    top_k: int,
    db: Session,
) -> tuple[list[Ticket], dict[int, float | None]]:
    """
    Internal helper used by:
    - GET  /tickets/{id}/similar
    - POST /tickets/{id}/suggested-response

    Returns (ordered_tickets, scores_by_id).
    """
    vec = embed_text(f"{ticket.title}\n\n{ticket.description}")
    matches = query_similar(vec, top_k=top_k + 5)  # extra to filter out self

    filtered = [m for m in matches if m.get("id") != str(ticket_id)]
    filtered = filtered[:top_k]

    ids: list[int] = []
    scores: dict[int, float | None] = {}
    for m in filtered:
        try:
            mid = int(m["id"])
        except Exception:
            continue
        ids.append(mid)
        scores[mid] = m.get("score")

    if not ids:
        return ([], {})

    stmt = select(Ticket).where(Ticket.id.in_(ids))
    tickets = list(db.scalars(stmt).all())
    by_id = {x.id: x for x in tickets}

    ordered: list[Ticket] = []
    for mid in ids:
        t = by_id.get(mid)
        if t:
            ordered.append(t)
    return (ordered, scores)

@router.post("", response_model=TicketOut)
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db)):
    t = Ticket(
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        source=payload.source,
        status="open",
    )
    db.add(t)
    db.commit()
    db.refresh(t)

    # Best-effort: store vector for semantic similarity / dedup.
    #
    # Important design goal for an MVP: ticket CRUD should NEVER depend on external
    # services. Pinecone is optional, so we only embed/upsert if configured.
    if settings.pinecone_api_key and settings.pinecone_index:
        try:
            # Using title + description yields better semantics than either field alone.
            vec = embed_text(f"{t.title}\n\n{t.description}")
            upsert_ticket_vector(t.id, vec)
        except Exception:
            # Avoid failing ticket creation due to vector store / embedding issues in MVP.
            pass

    return t

@router.get("", response_model=List[TicketOut])
def list_tickets(status: Optional[str] = None, severity: Optional[str] = None, db: Session = Depends(get_db)):
    stmt = select(Ticket)
    if status:
        stmt = stmt.where(Ticket.status == status)
    if severity:
        stmt = stmt.where(Ticket.severity == severity)
    return list(db.scalars(stmt).all())

@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: int, db: Session = Depends(get_db)):
    t = db.get(Ticket, ticket_id)
    if not t:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return t

@router.patch("/{ticket_id}", response_model=TicketOut)
def update_ticket(ticket_id: int, payload: TicketUpdate, db: Session = Depends(get_db)):
    t = db.get(Ticket, ticket_id)
    if not t:
        raise HTTPException(status_code=404, detail="Ticket not found")

    content_changed = False
    if payload.title is not None:
        t.title = payload.title
        content_changed = True
    if payload.description is not None:
        t.description = payload.description
        content_changed = True
    if payload.severity is not None:
        t.severity = payload.severity
    if payload.status is not None:
        t.status = payload.status
    if payload.source is not None:
        t.source = payload.source

    t.updated_at = datetime.utcnow()
    db.add(t)
    db.commit()
    db.refresh(t)

    if content_changed:
        if settings.pinecone_api_key and settings.pinecone_index:
            try:
                # Keep vector store in sync with the canonical SQL record.
                vec = embed_text(f"{t.title}\n\n{t.description}")
                upsert_ticket_vector(t.id, vec)
            except Exception:
                pass

    return t


@router.get("/{ticket_id}/similar", response_model=List[SimilarTicketOut])
def similar_tickets(ticket_id: int, top_k: int = 5, db: Session = Depends(get_db)):
    if top_k < 1 or top_k > 25:
        raise HTTPException(status_code=400, detail="top_k must be between 1 and 25")

    t = db.get(Ticket, ticket_id)
    if not t:
        raise HTTPException(status_code=404, detail="Ticket not found")

    if not settings.pinecone_api_key or not settings.pinecone_index:
        raise HTTPException(
            status_code=501,
            detail="Pinecone is not configured. Set PINECONE_API_KEY and PINECONE_INDEX in .env",
        )

    try:
        similar_rows, scores = _fetch_similar_ticket_rows(
            ticket=t, ticket_id=ticket_id, top_k=top_k, db=db
        )
    except VectorStoreNotConfigured as e:
        raise HTTPException(status_code=501, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Vector search failed: {e}")

    if not similar_rows:
        return []

    # Preserve vector-search ordering
    out: list[SimilarTicketOut] = []
    for mt in similar_rows:
        snippet = (mt.description or "").strip().replace("\n", " ")
        snippet = snippet[:200] + ("…" if len(snippet) > 200 else "")
        out.append(
            SimilarTicketOut(
                id=mt.id,
                score=scores.get(mt.id),
                title=mt.title,
                severity=mt.severity,
                status=mt.status,
                source=mt.source,
                snippet=snippet,
                created_at=mt.created_at,
                updated_at=mt.updated_at,
            )
        )

    return out


@router.post("/{ticket_id}/suggested-response", response_model=SuggestedResponseOut)
async def suggested_response(
    ticket_id: int,
    top_k: int = 5,
    mode: str = "response_plan",
    db: Session = Depends(get_db),
):
    """
    RAG-lite endpoint:
    - pulls the ticket from SQLite
    - (optionally) retrieves similar tickets from Pinecone
    - asks a Hugging Face LLM to draft a SOC-style response plan
    """
    if top_k < 0 or top_k > 10:
        raise HTTPException(status_code=400, detail="top_k must be between 0 and 10")

    t = db.get(Ticket, ticket_id)
    if not t:
        raise HTTPException(status_code=404, detail="Ticket not found")

    if mode not in {"response_plan", "digest_summary"}:
        raise HTTPException(status_code=400, detail="mode must be response_plan or digest_summary")

    similar_rows: list[Ticket] = []
    if settings.pinecone_api_key and settings.pinecone_index and top_k > 0:
        try:
            similar_rows, _scores = _fetch_similar_ticket_rows(
                ticket=t, ticket_id=ticket_id, top_k=top_k, db=db
            )
        except Exception:
            # Graceful degradation: still produce an answer without retrieved context.
            similar_rows = []

    # Build a compact context block. Keep it short so the request stays fast.
    context_lines: list[str] = []
    for i, st in enumerate(similar_rows[:top_k], start=1):
        snippet = (st.description or "").strip().replace("\n", " ")
        snippet = snippet[:220] + ("…" if len(snippet) > 220 else "")
        context_lines.append(
            f"{i}. title={st.title!r} severity={st.severity} status={st.status} source={st.source} snippet={snippet!r}"
        )

    context_block = "\n".join(context_lines) if context_lines else "(no similar tickets retrieved)"

    # MITRE enrichment can be CPU heavy if STIX parsing kicks in.
    # Run it in a threadpool so we don't block the server event loop.
    mitre_matches = await run_in_threadpool(
        suggest_techniques, f"{t.title}\n\n{t.description}", 6
    )
    mitre_block = "\n".join(
        [
            f"- {m.technique.technique_id} {m.technique.name} ({', '.join(m.technique.tactics)}): {m.rationale}"
            for m in mitre_matches
        ]
    ) or "(no ATT&CK techniques suggested)"

    if mode == "digest_summary":
        prompt = f"""You are a SOC analyst. Summarize the ticket below as a daily cyber-news digest for a SOC.

Requirements:
- Keep it short and scannable.
- Provide: (1) 5–10 bullet headlines (2) key themes (3) potential SOC impact (4) suggested follow-ups.
- Do NOT invent facts. Use only what is in the ticket.

Ticket (daily digest):
- title: {t.title}
- description:
{t.description}

MITRE ATT&CK hints (optional):
{mitre_block}
"""
    else:
        prompt = f"""You are a SOC analyst assistant. Write a practical response plan for the ticket below.

Requirements:
- Keep it concise and actionable.
- Provide: (1) quick triage summary (2-3 lines), (2) investigation steps (5-8 bullets),
  (3) containment/mitigation checks (3-6 bullets), (4) what to document as resolution notes.
- Do NOT invent facts. If information is missing, state assumptions explicitly.

Ticket:
- title: {t.title}
- severity: {t.severity}
- source: {t.source}
- status: {t.status}
- description: {t.description}

Similar historical tickets (for context / reuse):
{context_block}

MITRE ATT&CK suggestions (rule-based; treat as hints):
{mitre_block}
"""

    if not settings.hf_api_token:
        raise HTTPException(status_code=501, detail="HF is not configured. Set HF_API_TOKEN in .env")

    try:
        # HF call is network-bound; run in threadpool to avoid blocking event loop.
        gen = await run_in_threadpool(generate_text, prompt)
    except HuggingFaceNotConfigured as e:
        raise HTTPException(status_code=501, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM generation failed: {e}")

    return SuggestedResponseOut(
        ticket_id=ticket_id,
        model=gen.model,
        similar_used=len(similar_rows[:top_k]),
        mitre_techniques=[
            MitreTechniqueOut(
                technique_id=m.technique.technique_id,
                name=m.technique.name,
                tactics=list(m.technique.tactics),
                url=m.technique.url,
                confidence=m.confidence,
                rationale=m.rationale,
            )
            for m in mitre_matches
        ],
        suggested_response=gen.text,
    )


@router.post("/{ticket_id}/enrich", response_model=EnrichmentOut)
async def enrich_ticket(ticket_id: int, db: Session = Depends(get_db)):
    """
    SOC-style enrichment endpoint (no external APIs):
    - extracts a few IOCs from title/description
    - suggests MITRE ATT&CK techniques with rationales (rule-based)
    """
    t = db.get(Ticket, ticket_id)
    if not t:
        raise HTTPException(status_code=404, detail="Ticket not found")

    text = f"{t.title}\n\n{t.description}"
    # Extraction + technique suggestion can be CPU-bound; avoid blocking server.
    iocs = await run_in_threadpool(extract_iocs, text)
    matches = await run_in_threadpool(suggest_techniques, text, 6)

    return EnrichmentOut(
        ticket_id=ticket_id,
        iocs=iocs,
        mitre=[
            MitreTechniqueOut(
                technique_id=m.technique.technique_id,
                name=m.technique.name,
                tactics=list(m.technique.tactics),
                url=m.technique.url,
                confidence=m.confidence,
                rationale=m.rationale,
            )
            for m in matches
        ],
    )
