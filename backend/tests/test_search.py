import pytest

from app.api import papers as papers_api
from app.core.config import get_settings
from app.services import storage

from .test_papers import fake_ingest
from .test_rendering import make_source


@pytest.fixture
def reading(client, monkeypatch):
    monkeypatch.setattr(papers_api, "_start_ingest", lambda pid, pdf_url=None: fake_ingest(pid, None, pdf_url))
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    pid = client.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    storage.save_source(make_source(pid))
    return client.post("/api/readings", json={"paper_id": pid}).json()["id"]


def test_search_papers_notes_conversations(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    client.post(f"/api/readings/{reading}/notes", json={"anchor": {"kind": "sentences", "sentence_ids": ["S0003"], "quote": "We reach 28.4 BLEU."}, "body": "Remember the BLEU number"})
    client.post(f"/api/readings/{reading}/ask", json={"question": "How is BLEU computed?"})
    r = client.get("/api/search", params={"q": "bleu"}).json()
    assert r["notes"][0]["snippet"] == "Remember the BLEU number" and r["notes"][0]["sentence_ids"] == ["S0003"]
    assert r["conversations"][0]["title"] == "How is BLEU computed?"
    assert client.get("/api/search", params={"q": "fake paper"}).json()["papers"][0]["title"] == "Fake Paper"
    assert client.get("/api/search", params={"q": "28.4"}).json()["notes"]  # matches the quoted passage too
    assert client.get("/api/search", params={"q": "b"}).status_code == 422  # too short


def test_search_is_private(client, reading):
    client.post(f"/api/readings/{reading}/notes", json={"body": "secret idea"})
    client.post("/api/auth/logout")
    client.post("/api/auth/signup", json={"username": "sam", "password": "pass"})
    r = client.get("/api/search", params={"q": "secret"}).json()
    assert r == {"papers": [], "notes": [], "conversations": []}


def test_snippet():
    from app.api.search import snippet

    s = snippet("a " * 100 + "needle" + " b" * 100, "needle", width=10)
    assert s.startswith("…") and "needle" in s and s.endswith("…")
