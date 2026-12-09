import pytest

from app.api import papers as papers_api
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Event
from app.services import memory, storage

from .test_papers import fake_ingest
from .test_rendering import make_source


@pytest.fixture
def reading(client, monkeypatch):
    monkeypatch.setattr(papers_api, "_start_ingest", lambda pid, pdf_url=None: fake_ingest(pid, None, pdf_url))
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    pid = client.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    storage.save_source(make_source(pid))
    plan = client.post(f"/api/papers/{pid}/plan-preview", json={"settings": {}}).json()
    plan["goal_items"] = ["Know the main claim", "Know the result"]
    for i in plan["items"]:
        i["action"] = "skip" if i["section_id"] == "sec-2" else "read"
    return client.post("/api/readings", json={"paper_id": pid, "plan": plan, "settings": {"progress_measure": "goal"}}).json()["id"]


def test_compact_memory_drops_empty_sections():
    md = "## Knows\n- softmax\n- dot products\n\n## Struggles with\n\n## Interests\n- VLMs\n"
    assert memory.compact(md) == "Knows: softmax; dot products. Interests: VLMs."
    assert memory.compact(memory.USER_MEMORY_TEMPLATE) == ""


def test_visibility_marks_sections_seen_then_read(client, reading):
    p = client.post(f"/api/readings/{reading}/progress", json={"visible": {"sec-1": 6_000}}).json()
    assert next(s for s in p["sections"] if s["section_id"] == "sec-1")["state"] == "seen"
    p = client.post(f"/api/readings/{reading}/progress", json={"visible": {"sec-1": 60_000, "nope": 5}}).json()
    s1 = next(s for s in p["sections"] if s["section_id"] == "sec-1")
    assert s1["state"] == "read" and s1["in_plan"]
    assert p["plan_read"] == 1 and p["plan_total"] == 2  # abstract + sec-1 in plan; sec-2 skipped
    assert p["label"].startswith("Your goal · 1 of 2 plan sections")
    with SessionLocal() as db:  # progress isn't logged as a memory event (it's computed by code)
        assert db.query(Event).count() == 0


def test_manual_ticks_and_goals(client, reading):
    p = client.put(f"/api/readings/{reading}/sections/sec-abstract", json={"done": True}).json()
    assert next(s for s in p["sections"] if s["section_id"] == "sec-abstract")["manual"] is True
    p = client.put(f"/api/readings/{reading}/goals/1", json={"done": True}).json()
    assert [g["done"] for g in p["goal_items"]] == [False, True]
    assert p["value"] == pytest.approx((1 + 1) / (2 + 2))
    lib = client.get("/api/readings").json()[0]
    assert lib["progress"] == pytest.approx(0.5) and lib["progress_label"].startswith("Your goal")
    # time on screen never un-ticks a manual choice
    client.put(f"/api/readings/{reading}/sections/sec-1", json={"done": False})
    p = client.post(f"/api/readings/{reading}/progress", json={"visible": {"sec-1": 120_000}}).json()
    assert next(s for s in p["sections"] if s["section_id"] == "sec-1")["state"] == "unread"
    assert client.post(f"/api/readings/{reading}/done").json()["measure"] == "goal"
    assert client.get(f"/api/readings/{reading}").json()["status"] == "done"


def test_goal_progress_uses_current_plan_across_legacy_settings(client, reading):
    path = f"/api/readings/{reading}"
    assert client.get(path).json()["goal_progress"] == 0

    client.put(f"{path}/sections/sec-2", json={"done": True})  # skipped section
    assert client.get(f"{path}/progress").json()["goal_progress"] == 0
    client.post(f"{path}/progress", json={"visible": {"sec-1": 60_000}})
    client.put(f"{path}/goals/1", json={"done": True})

    for measure in ("paper", "hidden"):
        settings = client.get(path).json()["settings"]
        settings["progress_measure"] = measure
        assert client.patch(f"{path}/settings", json={"settings": settings, "replan": False}).is_success
        assert client.get(f"{path}/progress").json()["goal_progress"] == pytest.approx(0.5)
        assert client.get("/api/readings").json()[0]["goal_progress"] == pytest.approx(0.5)

    plan = client.get(f"{path}/plan").json()
    plan["goal_items"] = ["Know the result", "Identify a limitation"]
    assert client.put(f"{path}/plan", json=plan).is_success
    progress = client.get(f"{path}/progress").json()
    assert [item["done"] for item in progress["goal_items"]] == [True, False]
    assert progress["goal_progress"] == pytest.approx(0.5)

    plan["goal_items"] = []
    for item in plan["items"]:
        item["action"] = "optional"
    assert client.put(f"{path}/plan", json=plan).is_success
    assert client.get(f"{path}/progress").json()["goal_progress"] is None
    assert client.get("/api/readings").json()[0]["goal_progress"] is None


def test_events_are_compact_and_exclude_feedback(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    anchor = {"kind": "sentences", "sentence_ids": ["S0003"], "quote": "We reach 28.4 BLEU."}
    client.post(f"/api/readings/{reading}/ask", json={"question": "How is BLEU computed exactly?", "anchor": anchor})
    client.post(f"/api/readings/{reading}/notes", json={"anchor": anchor, "label": "question", "body": "check bleu"})
    client.post("/api/feedback", json={"target_type": "definition", "target_id": "BLEU", "value": "not_helpful", "reason": "too_technical"})
    with SessionLocal() as db:
        events = [(e.type, e.summary) for e in db.query(Event).order_by(Event.id)]
    assert ("ask", "asked (§1): How is BLEU computed exactly?") in events
    assert ("note", "note [question] (§1): check bleu") in events
    assert all("feedback" not in t and "helpful" not in s for t, s in events)


def test_memory_update_writes_capped_files_and_marks_events(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    client.post(f"/api/readings/{reading}/notes", json={"body": "a"})
    text = client.post("/api/me/memory/refresh").json()["text"]
    assert text.startswith("## Knows")  # fake model returns empty lists -> empty sections, still well-formed
    with SessionLocal() as db:
        assert db.query(Event).filter(Event.processed.is_(False)).count() == 0
    assert client.get(f"/api/readings/{reading}/memory").json()["text"].startswith("## Understood")
    client.put(f"/api/readings/{reading}/memory", json={"text": "## Understood\n- attention\n"})
    assert "attention" in client.get(f"/api/readings/{reading}/memory").json()["text"]


def test_memory_reaches_the_prompt(client, reading):
    from app.core.db import SessionLocal as S
    from app.models import Reading
    from app.services.interactions import load_ctx

    me = client.get("/api/me").json()
    memory.write_user_memory(me["id"], "## Knows\n- softmax\n## Struggles with\n")
    with S() as db:
        r = db.get(Reading, reading)
        client.post(f"/api/readings/{reading}/progress", json={"visible": {"sec-1": 60_000}})
        db.refresh(r)
        ctx = load_ctx(db, r, me["id"])
    text = ctx.reader_text()
    assert "Knows: softmax." in text and "Struggles" not in text
    assert "Progress: read 1" in text
