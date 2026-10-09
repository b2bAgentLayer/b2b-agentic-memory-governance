from mgl import sanitize
from mgl.sensitivity import SensitivitySpan


def test_mask_replaces_spans_with_placeholders():
    text = "Call John Smith at 555-1234."
    spans = [SensitivitySpan(text="John Smith", label="PERSON", start=5, end=15, confidence=0.9)]
    masked = sanitize.mask(text, spans)
    assert "John Smith" not in masked
    assert "[PERSON]" in masked


def test_mask_no_spans_returns_original():
    assert sanitize.mask("hello world", []) == "hello world"


def test_encrypt_decrypt_roundtrip(tmp_path, monkeypatch):
    from mgl.config import settings

    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "mgl.sqlite3"))
    monkeypatch.setattr(settings, "encryption_key_b64", None)

    plaintext = "super secret contract terms"
    token = sanitize.encrypt(plaintext)
    assert token.startswith("enc:")
    assert sanitize.decrypt(token) == plaintext


def test_decrypt_passthrough_for_non_encrypted():
    assert sanitize.decrypt("plain text") == "plain text"


def test_ollama_summarizes_through_openai_compatible_client(monkeypatch):
    from mgl import llm
    from mgl.config import settings

    monkeypatch.setattr(settings, "llm_provider", "ollama")
    monkeypatch.setattr(
        llm,
        "_ollama_summarize",
        lambda text: "A confidential note about an acquisition.",
    )

    assert llm.summarize("Confidential acquisition details.") == (
        "A confidential note about an acquisition."
    )


def test_ollama_summary_failure_uses_fallback(monkeypatch):
    from mgl import llm
    from mgl.config import settings

    monkeypatch.setattr(settings, "llm_provider", "ollama")
    monkeypatch.setattr(llm, "_ollama_summarize", lambda text: (_ for _ in ()).throw(RuntimeError()))

    assert llm.summarize("First sentence. Second sentence.") == (
        "First sentence. Second sentence."
    )
