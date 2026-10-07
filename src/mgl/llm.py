"""Thin LLM wrapper used by the agent (intent routing, response synthesis)
and by the Summarize sanitization action.

Falls back to deterministic, dependency-free logic when no API key is
configured, so the whole system remains runnable/demoable without any
paid API access.
"""
from __future__ import annotations

import json
from urllib.request import Request, urlopen

from .config import settings


def _ollama_summarize(text: str) -> str:
    payload = json.dumps(
        {
            "model": settings.ollama_model,
            "max_tokens": 200,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Summarize the following note in one short sentence, "
                        "removing specific confidential details while keeping "
                        "enough context to be useful later:\n\n" + text
                    ),
                }
            ],
        }
    ).encode("utf-8")
    request = Request(
        settings.ollama_base_url.rstrip("/") + "/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    content = result["choices"][0]["message"]["content"]
    if not content or not content.strip():
        raise ValueError("Ollama returned an empty summary")
    return content.strip()


def _fallback_summarize(text: str, max_sentences: int = 2) -> str:
    """Extractive fallback: first N sentences, then hard length cap."""
    sentences = [s.strip() for s in text.replace("\n", " ").split(".") if s.strip()]
    summary = ". ".join(sentences[:max_sentences])
    summary = summary[:280]
    return summary + ("." if summary and not summary.endswith(".") else "")


def summarize(text: str) -> str:
    if settings.llm_provider.lower() == "ollama":
        try:
            return _ollama_summarize(text)
        except Exception:
            pass  # Keep the offline fallback if Ollama is unavailable.
        return _fallback_summarize(text)

    if settings.anthropic_api_key:
        try:
            import anthropic

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=200,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "Summarize the following note in one short sentence, "
                            "removing specific confidential details but keeping enough "
                            "context to be useful later:\n\n" + text
                        ),
                    }
                ],
            )
            return resp.content[0].text.strip()
        except Exception:
            return _fallback_summarize(text)
    if settings.openai_api_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=settings.openai_api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                max_tokens=200,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            "Summarize the following note in one short sentence, "
                            "removing specific confidential details but keeping enough "
                            "context to be useful later:\n\n" + text
                        ),
                    }
                ],
            )
            return resp.choices[0].message.content.strip()
        except Exception:
            return _fallback_summarize(text)
    return _fallback_summarize(text)


_STORE_KEYWORDS = (
    "remember", "note that", "save this", "for future reference",
    "keep in mind", "record that", "log that", "store this",
)


def classify_intent(message: str) -> str:
    """Returns 'store' or 'retrieve'. Rule-based fallback if no LLM key."""
    lowered = message.lower()
    if any(k in lowered for k in _STORE_KEYWORDS):
        return "store"
    if lowered.rstrip().endswith("?") or lowered.startswith((
        "what", "who", "when", "where", "why", "how", "did", "do you",
        "does", "is there", "can you tell",
    )):
        return "retrieve"

    if settings.anthropic_api_key:
        try:
            import anthropic

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=10,
                messages=[{
                    "role": "user",
                    "content": (
                        "Reply with exactly one word, 'store' or 'retrieve', for whether "
                        f"this message is providing new info to remember or asking a "
                        f"question about past info: {message}"
                    ),
                }],
            )
            out = resp.content[0].text.strip().lower()
            return "store" if "store" in out else "retrieve"
        except Exception:
            pass
    # default: treat declarative statements as new info to store
    return "store"


def synthesize_answer(query: str, memories: list[str]) -> str:
    if not memories:
        return "I don't have any stored memory relevant to that yet."
    if settings.anthropic_api_key:
        try:
            import anthropic

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
            context = "\n".join(f"- {m}" for m in memories)
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=300,
                messages=[{
                    "role": "user",
                    "content": (
                        f"Using only the memories below, answer the question concisely.\n\n"
                        f"Memories:\n{context}\n\nQuestion: {query}"
                    ),
                }],
            )
            return resp.content[0].text.strip()
        except Exception:
            pass
    return "Relevant memories found:\n" + "\n".join(f"- {m}" for m in memories)
