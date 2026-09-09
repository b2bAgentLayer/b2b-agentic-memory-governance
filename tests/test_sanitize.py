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
