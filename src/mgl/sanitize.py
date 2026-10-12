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


_SEMANTIC_NOOP_REDACTION_NOTICE = (
    "[Summary withheld: content flagged as sensitive by contextual "
    "resemblance, not an identifiable span; original wording not retained.]"
)


def summarize(text: str) -> str:
    return llm.summarize(text)


def apply(
    action: SanitizationAction,
    text: str,
    spans: list[SensitivitySpan],
    semantic_dominant: bool = False,
) -> str | None:
    """Returns the content to persist, or None for DELETE (nothing stored).

    semantic_dominant (from SensitivityResult): kept for callers and for
    API stability, but no longer consulted here. It used to gate
    SUMMARIZE's no-op safety check (only firing when the semantic signal,
    not spans, drove sensitivity) - found this session to be the wrong
    condition: a no-op summary is unsafe even when spans ARE what
    triggered the flag, because masking spans alone can still leave the
    surrounding narrative stating the protected fact outright (e.g.
    "...we found evidence of unauthorized access...this is now a
    confidential security incident..." survived verbatim past
    [MONEY]/[DATE_TIME] redaction, semantic_dominant=False). The check is
    now unconditional on whether summarize() actually changed anything.
    """
    if action == SanitizationAction.NONE:
        return text
    if action == SanitizationAction.MASK:
        return mask(text, spans)
    if action == SanitizationAction.SUMMARIZE:
        # Mask sensitive spans before summarizing: the offline extractive
        # fallback (first N sentences) is a no-op on short, single-sentence
        # notes, which would otherwise leave raw secrets untouched even
        # though the record is labeled "summarize".
        masked = mask(text, spans) if spans else text
        result = summarize(masked)
        if result.strip() == masked.strip():
            # The summarizer didn't actually change anything - masking
            # spans alone is all that happened, which is just MASK's own
            # behavior under a label that implies stronger protection.
            # Found this session: gating this on semantic_dominant missed
            # real leaks where entity spans (confirmed semantic_dominant=
            # False) WERE masked correctly but the surrounding narrative
            # still stated the protected fact outright (e.g. "we found
            # evidence of unauthorized access... this is now a
            # confidential security incident under active investigation"
            # survived verbatim past [MONEY]/[DATE_TIME] redaction). A
            # no-op summary is unsafe regardless of why the record was
            # flagged - only trust a summary that's genuinely different.
            return _SEMANTIC_NOOP_REDACTION_NOTICE
        return result
    if action == SanitizationAction.ENCRYPT:
        return encrypt(text)
    if action == SanitizationAction.DELETE:
        return None
    raise ValueError(f"Unknown action: {action}")
