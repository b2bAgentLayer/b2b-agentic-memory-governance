from mgl import store
from mgl.config import settings


class _FakeCollection:
    def __init__(self, count):
        self._count = count

    def count(self):
        return self._count


def test_all_similarities_requests_top_k_when_no_exclude(monkeypatch):
    monkeypatch.setattr(store, "_get_collection", lambda: _FakeCollection(count=1000))
    captured = {}

    def fake_query(embedding, top_k, tenant_id=None):
        captured["top_k"] = top_k
        return [
            {"id": f"r{i}", "document": "", "similarity": 1.0 - i * 0.01, "metadata": {}}
            for i in range(top_k)
        ]

    monkeypatch.setattr(store, "query", fake_query)
    results = store.all_similarities([0.0], tenant_id="t1")

    assert captured["top_k"] == settings.drift_top_k
    assert len(results) == settings.drift_top_k


def test_all_similarities_fetches_one_extra_when_excluding_self(monkeypatch):
    """A record queried with its own embedding typically comes back as its
    own nearest neighbour - filtering it out must not cost a real slot."""
    monkeypatch.setattr(store, "_get_collection", lambda: _FakeCollection(count=1000))
    captured = {}

    def fake_query(embedding, top_k, tenant_id=None):
        captured["top_k"] = top_k
        return [{"id": "self-id", "document": "", "similarity": 1.0, "metadata": {}}] + [
            {"id": f"r{i}", "document": "", "similarity": 0.9 - i * 0.01, "metadata": {}}
            for i in range(top_k - 1)
        ]

    monkeypatch.setattr(store, "query", fake_query)
    results = store.all_similarities([0.0], exclude_id="self-id", tenant_id="t1")

    assert captured["top_k"] == settings.drift_top_k + 1
    assert len(results) == settings.drift_top_k
    assert all(r["id"] != "self-id" for r in results)


def test_all_similarities_clamps_fetch_to_collection_size(monkeypatch):
    monkeypatch.setattr(store, "_get_collection", lambda: _FakeCollection(count=3))
    captured = {}

    def fake_query(embedding, top_k, tenant_id=None):
        captured["top_k"] = top_k
        return [{"id": "self-id", "document": "", "similarity": 1.0, "metadata": {}}]

    monkeypatch.setattr(store, "query", fake_query)
    store.all_similarities([0.0], exclude_id="self-id")

    assert captured["top_k"] == 3  # min(drift_top_k + 1, total)


def test_all_similarities_empty_collection_returns_empty(monkeypatch):
    monkeypatch.setattr(store, "_get_collection", lambda: _FakeCollection(count=0))
    assert store.all_similarities([0.0]) == []
