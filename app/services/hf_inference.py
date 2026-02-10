from __future__ import annotations

"""
Minimal Hugging Face Inference API client (text generation).

Goal:
- Keep the project "GitHub runnable" without forcing a heavy local LLM setup.
- Provide a realistic SOC feature: suggested response / triage steps (RAG-lite).

Notes:
- Hugging Face migrated the legacy `api-inference.huggingface.co` endpoint to
  the newer Inference Providers router.
- We use `huggingface_hub.InferenceClient` to handle routing/provider selection.
"""

from dataclasses import dataclass
import time

from app.core.config import settings


class HuggingFaceNotConfigured(RuntimeError):
    pass


@dataclass(frozen=True)
class HFGenerationResult:
    model: str
    text: str


def _hf_headers() -> dict[str, str]:
    if not settings.hf_api_token:
        raise HuggingFaceNotConfigured(
            "Hugging Face is not configured. Set HF_API_TOKEN in .env"
        )
    return {"Authorization": f"Bearer {settings.hf_api_token}"}


def generate_text(prompt: str) -> HFGenerationResult:
    """
    Calls the HF Inference API and returns generated text.

    We use a plain prompt and route it through chat completion first (preferred),
    since many Inference Providers expose LLMs primarily via the conversational API.
    """
    if not settings.hf_api_token:
        raise HuggingFaceNotConfigured("Hugging Face is not configured. Set HF_API_TOKEN in .env")

    model = settings.hf_text_model

    try:
        from huggingface_hub import InferenceClient  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "huggingface_hub is required for HF inference routing. "
            "Install dependencies (pip install -r requirements.txt)."
        ) from e

    client = InferenceClient(token=settings.hf_api_token, timeout=settings.hf_timeout_s)

    # Small retry loop for "model is loading" style failures.
    last_err: Exception | None = None
    for _attempt in range(1, 4):
        try:
            # Preferred path: chat completion (OpenAI-style), supported by most instruct/chat LLMs.
            chat = client.chat_completion(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a SOC analyst assistant. Be concise, practical, and avoid hallucinating. "
                            "If critical info is missing, state assumptions explicitly."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                model=model,
                max_tokens=settings.hf_max_new_tokens,
            )

            content = getattr(chat.choices[0].message, "content", None)  # type: ignore[attr-defined]
            if content and str(content).strip():
                return HFGenerationResult(model=model, text=str(content).strip())

            # Fallback: some providers/models may still support classic text generation.
            text = client.text_generation(
                prompt,
                model=model,
                max_new_tokens=settings.hf_max_new_tokens,
                return_full_text=False,
            )
            return HFGenerationResult(model=model, text=str(text).strip())
        except Exception as e:
            # Keep it simple: backoff a bit and retry (covers 503/model loading cases).
            time.sleep(2.0)
            last_err = e

    raise RuntimeError(f"HF Inference API request failed after retries: {last_err}")

