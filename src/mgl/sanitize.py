"""M8 - Sanitization Executor.

Applies the action chosen by M7 to the raw memory content:
  - MASK:      type-aware placeholders over detected spans (Presidio-style)
  - SUMMARIZE: LLM (or extractive fallback) condensation, see llm.py
  - ENCRYPT:   AES-256-GCM, key stored locally (or from MGL_ENCRYPTION_KEY)
  - DELETE:    tombstoned, never embedded/stored in the vector index
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import llm
from .config import settings
from .models import SanitizationAction
from .sensitivity import SensitivitySpan


def _get_or_create_key() -> bytes:
    if settings.encryption_key_b64:
        return base64.b64decode(settings.encryption_key_b64)
    key_path = Path(settings.sqlite_path).parent / "encryption.key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        return base64.b64decode(key_path.read_text())
    key = AESGCM.generate_key(bit_length=256)
    key_path.write_text(base64.b64encode(key).decode())
    return key


def encrypt(text: str) -> str:
    key = _get_or_create_key()
    aesgcm = AESGCM(key)
    nonce = os.urandom(12)
    ct = aesgcm.encrypt(nonce, text.encode("utf-8"), None)
    return "enc:" + base64.b64encode(nonce + ct).decode()


def decrypt(token: str) -> str:
    if not token.startswith("enc:"):
        return token
    key = _get_or_create_key()
    aesgcm = AESGCM(key)
    raw = base64.b64decode(token[len("enc:") :])
    nonce, ct = raw[:12], raw[12:]
    return aesgcm.decrypt(nonce, ct, None).decode("utf-8")


def mask(text: str, spans: list[SensitivitySpan]) -> str:
    if not spans:
        return text
    out = text
    for s in sorted(spans, key=lambda s: s.start, reverse=True):
        placeholder = f"[{s.label}]"
        out = out[: s.start] + placeholder + out[s.end :]
    return out


_NO_SPANS_REDACTION_NOTICE = (
    "[Summary withheld: content flagged as sensitive by contextual "
    "resemblance, not an identifiable span; original wording not retained.]"
)


def summarize(text: str) -> str:
    return llm.summarize(text)


def apply(action: SanitizationAction, text: str, spans: list[SensitivitySpan]) -> str | None:
    """Returns the content to persist, or None for DELETE (nothing stored)."""
    if action == SanitizationAction.NONE:
        return text
    if action == SanitizationAction.MASK:
        return mask(text, spans)
    if action == SanitizationAction.SUMMARIZE:
        if spans:
            # Mask sensitive spans before summarizing: the offline
            # extractive fallback (first N sentences) is a no-op on short,
            # single-sentence notes, which would otherwise leave raw
            # secrets untouched even though the record is labeled
            # "summarize".
            return summarize(mask(text, spans))
        # No identifiable spans: sensitivity here came from the semantic/
        # contextual signal (sensitivity._semantic_score comparing against
        # confidentiality exemplars), not a specific substring - there is
        # nothing to mask, and the whole text is what's being judged
        # sensitive. If the summarizer (LLM or offline fallback) fails to
        # actually change the wording - which the offline extractive
        # fallback does verbatim on short text - passing it through would
        # silently leak the exact content that got flagged. Only trust a
        # summary that's genuinely different; otherwise redact generically.
        result = summarize(text)
        if result.strip() == text.strip():
            return _NO_SPANS_REDACTION_NOTICE
        return result
    if action == SanitizationAction.ENCRYPT:
        return encrypt(text)
    if action == SanitizationAction.DELETE:
        return None
    raise ValueError(f"Unknown action: {action}")
