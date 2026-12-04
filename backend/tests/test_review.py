from datetime import timedelta

import pytest

from app.api import papers as papers_api
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import QuizItem
from app.services import review, storage
from app.services.llm.providers.base import ProviderError

from .test_papers import fake_ingest
from .test_rendering import make_source


@pytest.fixture
def reading(client, monkeypatch):
    monkeypatch.setattr(papers_api, "_start_ingest", lambda pid, pdf_url=None: fake_ingest(pid, None, pdf_url))
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    pid = client.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    storage.save_source(make_source(pid))
    return client.post("/api/readings", json={"paper_id": pid}).json()["id"]


def add_item(reading_id: int, q: str, sources=("S0003",), origin="auto", due_in_days=None, scope="paper") -> int:
    with SessionLocal() as db:
        item = QuizItem(reading_id=reading_id, origin=origin, question=q, options=["a", "b", "c"], answer="b", explanation="because", sources=list(sources), scope=scope)
        if due_in_days is not None:
            item.due_at = review.now() + timedelta(days=due_in_days)
            item.times_answered = 1
        db.add(item)
        db.commit()
        return item.id


def test_spaced_repetition_intervals(client, reading):
    qid = add_item(reading, "Q1")
    r = client.post(f"/api/quiz/{qid}/answer", json={"choice": 1}).json()
    assert r["correct"] and r["next_review_days"] == 1.0
    r = client.post(f"/api/quiz/{qid}/answer", json={"choice": 1}).json()
    assert r["next_review_days"] == pytest.approx(2.1)  # 1 day × ease 2.1
    r = client.post(f"/api/quiz/{qid}/answer", json={"choice": 0}).json()
    assert not r["correct"] and r["next_review_days"] == 1.0 and r["answer"] == "b"


def test_due_first_then_new_and_scope(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    later = add_item(reading, "not due yet", due_in_days=5)
    due = add_item(reading, "due now", due_in_days=-1)
    new = add_item(reading, "never answered", sources=("S0006",))  # in sec-2
    noted = add_item(reading, "from my notes", origin="notes")
    got = [q["id"] for q in client.post(f"/api/readings/{reading}/quiz/next", json={}).json()]
    assert got[0] == due and later not in got and set(got) <= {due, new, noted}
    only_notes = [q["id"] for q in client.post(f"/api/readings/{reading}/quiz/next", json={"only_notes": True}).json()]
    assert only_notes == [noted]
    sec2 = [q["id"] for q in client.post(f"/api/readings/{reading}/quiz/next", json={"scope": "section:sec-2"}).json()]
    assert sec2 == [new]  # fake model generates no extra questions
    assert client.get("/api/review/due").json()[0]["due_questions"] == 1


def test_compare_summary_reminder_and_overview(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    assert client.post(f"/api/readings/{reading}/summary/compare", json={"text": "short"}).status_code == 400
    out = client.post(f"/api/readings/{reading}/summary/compare", json={"text": "The paper replaces recurrence with attention."}).json()
    assert set(out) == {"key_points", "feedback"}
    ov = client.post(f"/api/readings/{reading}/reminders", json={"days": 3}).json()
    assert ov["reminder_due"] and ov["last_summary"] is not None
    assert client.get("/api/review/due").json()[0]["reminder_due"] == ov["reminder_due"]


def test_review_notes_have_locations(client, reading):
    client.post(f"/api/readings/{reading}/notes", json={"anchor": {"kind": "sentences", "sentence_ids": ["S0004"], "quote": "Attention mixes tokens."}, "body": "key"})
    notes = client.get(f"/api/readings/{reading}/review/notes").json()
    assert notes[0]["where"] == "§1.1" and notes[0]["quote"] == "Attention mixes tokens."


def test_questions_can_be_saved_and_unsaved(client, reading):
    qid = add_item(reading, "Save me")
    assert client.get(f"/api/readings/{reading}/quiz/saved").json() == []

    saved = client.put(f"/api/quiz/{qid}/saved", json={"saved": True}).json()
    assert saved["saved"] is True
    assert [q["id"] for q in client.get(f"/api/readings/{reading}/quiz/saved").json()] == [qid]

    unsaved = client.put(f"/api/quiz/{qid}/saved", json={"saved": False}).json()
    assert unsaved["saved"] is False
    assert client.get(f"/api/readings/{reading}/quiz/saved").json() == []


def test_answer_backfills_a_citation_for_an_older_question(client, reading):
    qid = add_item(reading, "What does attention mix?", sources=())
    answer = client.post(f"/api/quiz/{qid}/answer", json={"choice": 1}).json()
    assert answer["sources"] == ["S0004"]


def test_concept_quiz_keeps_cached_questions_when_generation_fails(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)

    def reject_key(*args, **kwargs):
        raise ProviderError("Incorrect API key provided")

    monkeypatch.setattr(review, "run_task", reject_key)
    add_item(reading, "Different concept", scope="concept:BLEU")
    endpoint = f"/api/readings/{reading}/quiz/next"
    body = {"scope": "concept:Attention"}
    response = client.post(endpoint, json=body)
    assert response.status_code == 503
    assert "rejected the API key" in response.json()["detail"]

    cached = add_item(reading, "How does attention work?", scope=body["scope"])
    response = client.post(endpoint, json=body)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [cached]


def test_review_is_private(client, reading):
    qid = add_item(reading, "Q")
    client.post("/api/auth/logout")
    client.post("/api/auth/signup", json={"username": "sam", "password": "pass"})
    assert client.post(f"/api/quiz/{qid}/answer", json={"choice": 1}).status_code == 404
    assert client.get(f"/api/readings/{reading}/review").status_code == 404
