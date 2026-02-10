# SOC Ticketing Lite — Semantic Dedup + MITRE Enrichment + (Optional) RAG-lite

A lightweight SOC-style ticketing API (FastAPI + SQLite) that demonstrates **real SOC value**:

- **Semantic “similar tickets” / dedup** (embeddings + vector search)
- **MITRE ATT&CK enrichment** (fast local index built from official STIX)
- **Optional suggested response** (RAG-lite via Hugging Face Inference API)

This is built as a portfolio-quality MVP: easy to run, easy to demo, and the features map to real SOC workflows (triage, dedup, reuse).

## Why this matters in a SOC

- **Dedup**: spot repeats/variants of the same incident wave
- **Reuse**: pull context from older tickets (“how did we solve this last time?”)
- **Triage speed**: semantic match beats keyword match when wording differs

## Architecture (high level)

```
Ticket (SQLite) ──► Embedding (SentenceTransformers, local) ──► Pinecone ──► Similar tickets
Ticket text ──────► IOC + MITRE mapping ──► attack_index.json (STIX-built) ──► Techniques + rationale
Ticket + context ─► HF Inference (optional) ──► Suggested response draft
```

## Features

- **Ticket CRUD**
  - `POST /tickets`
  - `GET /tickets`
  - `GET /tickets/{id}`
  - `PATCH /tickets/{id}`
- **Similar tickets (semantic)**
  - `GET /tickets/{id}/similar?top_k=5`
- **MITRE ATT&CK enrichment**
  - `POST /tickets/{id}/enrich`
- **Suggested response (optional, RAG-lite)**
  - `POST /tickets/{id}/suggested-response?top_k=0..10`
- **Convenience**
  - `GET /` → redirects to `/docs`
  - `GET /healthz`

## Quickstart (Mac)

```bash
cd soc-ticketing-lite
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env (Pinecone + optional HF token)

python -m uvicorn app.main:app --reload --port 8000
```

Open:
- API docs: `http://127.0.0.1:8000/docs`

## Demo (proof)

In another terminal (while the API is running):

```bash
bash scripts/demo.sh
```

## GUI (Streamlit)

Run the API first, then in another terminal:

```bash
source .venv/bin/activate
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Tip: If your API is on port 8001, set `API_URL` when launching Streamlit:

```bash
API_URL=http://127.0.0.1:8001 streamlit run streamlit_app.py
```

## Local n8n (daily cyber news digest)

This runs a local n8n instance that creates a **daily “cyber news digest” ticket** and writes `docs/daily-digest.md`.

Security note: n8n is protected with Basic Auth via `.env.n8n` and only bound to `127.0.0.1`.

1) Create `.env.n8n` from the example (do not commit it):

```bash
cp .env.n8n.example .env.n8n
```

2) Start your API (FastAPI) locally (example uses port 8001).
3) Start n8n:

```bash
docker compose -f docker-compose.n8n.yml up
```

4) Open n8n: `http://localhost:5678`
5) Import workflow:
- n8n UI → **Workflows** → **Import from File**
- Select: `n8n/workflows/daily_cyber_digest.json`

Configure if needed (docker env vars in `docker-compose.n8n.yml`):
- `SOC_API_URL` (where your FastAPI runs)
- `CYBER_RSS_URL` (RSS feed)
- `DIGEST_TOP_N`

If you also want an LLM-written summary in the ticket:
- Set `HF_API_TOKEN` for the FastAPI process (in `.env` or as an env var when starting uvicorn)
- The n8n workflow calls `/tickets/{id}/suggested-response?mode=digest_summary&top_k=0` and then PATCHes the ticket description.

Note: Some n8n setups block `$env` access inside nodes for security. The included
workflow file uses hardcoded URLs by default (RSS + SOC API). You can edit the
RSS URL and API URL directly in the n8n nodes after import.

## MITRE ATT&CK (STIX-backed, fast)

MITRE enrichment at runtime uses a **small local index** (`data/attack_index.json`) so requests don’t “hang”.

To build the index (one-time):

```bash
source .venv/bin/activate
pip install -r requirements-mitre.txt
python -m scripts.fetch_mitre_stix
```

Notes:
- `data/*.json` is **not committed** (see `.gitignore`)

## Hugging Face (optional)

The LLM endpoint is disabled until you set `HF_API_TOKEN`.

Note: Hugging Face migrated the legacy Inference API; this project uses the newer
Inference Providers routing via `huggingface_hub.InferenceClient`. Your token must
have Inference permissions enabled.

You can set it either:

- **In `.env`**:
  - `HF_API_TOKEN=hf_...`
- **Or at runtime (no .env secrets)**:

```bash
HF_API_TOKEN="hf_..." python -m uvicorn app.main:app --reload --port 8000
```

## Configuration

See `.env.example` for all supported variables:
- `PINECONE_API_KEY`, `PINECONE_INDEX`, `PINECONE_NAMESPACE`
- `EMBEDDING_MODEL`
- `HF_API_TOKEN`, `HF_TEXT_MODEL`, `HF_TIMEOUT_S`, `HF_MAX_NEW_TOKENS`
- `MITRE_STIX_PATH`, `MITRE_INDEX_PATH`

## Troubleshooting (quick)

- **`uvicorn: command not found`**: use `python -m uvicorn ...` (works even if `uvicorn` isn’t on PATH) and ensure `.venv` is activated.
- **`HF is not configured`**: set `HF_API_TOKEN` in `.env` or export it before starting the server.
- **MITRE enrichment slow**: run `python -m scripts.fetch_mitre_stix` to build `data/attack_index.json`.

## License

MIT
