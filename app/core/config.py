from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_PATH = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    # Use an absolute path so `.env` is loaded no matter where uvicorn is started from.
    model_config = SettingsConfigDict(env_file=str(_ENV_PATH), env_file_encoding="utf-8", extra="ignore")

    # Embeddings
    # Used by SentenceTransformers. Default is small/fast and returns 384-dim vectors.
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Pinecone (optional; app still works without it)
    # If not set, we skip embedding/upsert during CRUD and return 501 on /similar.
    pinecone_api_key: str | None = None
    pinecone_index: str | None = None
    pinecone_namespace: str = "tickets"

    # Hugging Face Inference API (optional)
    # If set, enables /tickets/{id}/suggested-response (RAG-lite).
    hf_api_token: str | None = None
    hf_text_model: str = "Qwen/Qwen2.5-1.5B-Instruct"
    hf_timeout_s: float = 60.0
    hf_max_new_tokens: int = 300

    # MITRE ATT&CK STIX (optional; if present we use mitreattack-python for ground-truth names/tactics)
    # Download via: python -m scripts.fetch_mitre_stix
    mitre_stix_path: str = "data/enterprise-attack.json"
    mitre_index_path: str = "data/attack_index.json"


settings = Settings()

