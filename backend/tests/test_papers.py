"""Papers + readings API. Network and parsing are stubbed: we test the flow, not docling."""

import io

import pytest

from app.api import papers as papers_api
from app.core.db import SessionLocal
from app.models import Paper
from app.schemas.source import Paragraph, Section, Sentence, SourceDoc
from app.services import storage


def fake_ingest(paper_id, report, pdf_url=None):
    with SessionLocal() as db:
        p = db.get(Paper, paper_id)
        p.title = p.title or "Fake Paper"
        p.abstract = "An abstract."
        p.tldr, p.tldr_source = "A tldr.", "semantic_scholar"
        p.status = "ready"
        db.commit()
    storage.save_source(
        SourceDoc(
            paper_id=paper_id, parser="fake", page_count=1,
            sections=[Section(id="sec-1", number="1", title="Intro", paragraph_ids=["P0001"])],
            paragraphs=[Paragraph(id="P0001", section_id="sec-1", sentence_ids=["S0001", "S0002"])],
            sentences=[Sentence(id="S0001", paragraph_id="P0001", text="One."), Sentence(id="S0002", paragraph_id="P0001", text="Two.")],
            order=[{"kind": "section", "id": "sec-1"}, {"kind": "paragraph", "id": "P0001"}],
        )
    )


@pytest.fixture(autouse=True)
def stub_ingest(monkeypatch):
    # Run the "job" synchronously with the fake ingest.
    def start(paper_id, pdf_url=None):
        fake_ingest(paper_id, None, pdf_url)

    monkeypatch.setattr(papers_api, "_start_ingest", start)


@pytest.fixture
def authed(client):
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    return client


def test_add_by_link_dedupes(authed):
    r = authed.post("/api/papers/link", json={"link": "https://arxiv.org/abs/1706.03762v7"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert r.json()["arxiv_id"] == "1706.03762"
    again = authed.post("/api/papers/link", json={"link": "arXiv:1706.03762"})
    assert again.json()["id"] == pid  # same paper, not re-ingested


def test_bad_link(authed):
    assert authed.post("/api/papers/link", json={"link": "not a paper"}).status_code == 400


def test_upload_rejects_non_pdf_and_dedupes_by_hash(authed):
    bad = authed.post("/api/papers/upload", files={"file": ("x.pdf", io.BytesIO(b"hello"), "application/pdf")})
    assert bad.status_code == 400
    pdf = b"%PDF-1.4\n% fake but starts right\n"
    a = authed.post("/api/papers/upload", files={"file": ("a.pdf", io.BytesIO(pdf), "application/pdf")})
    b = authed.post("/api/papers/upload", files={"file": ("b.pdf", io.BytesIO(pdf), "application/pdf")})
    assert a.status_code == 201 and a.json()["id"] == b.json()["id"]


def test_reading_flow(authed):
    pid = authed.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    assert authed.get(f"/api/papers/{pid}/source").json()["sentences"][0]["id"] == "S0001"

    r = authed.post("/api/readings", json={"paper_id": pid})
    assert r.status_code == 201
    rid = r.json()["id"]
    assert authed.post("/api/readings", json={"paper_id": pid}).json()["id"] == rid  # one per user
    assert authed.get(f"/api/papers/{pid}").json()["reading_id"] == rid

    pos = authed.patch(f"/api/readings/{rid}/position", json={"section_id": "sec-1", "sentence_id": "S0002"}).json()
    assert pos["status"] == "in_progress" and pos["progress_label"] == "Whole paper · 0%"
    assert pos["current_section_title"] == "§1 Intro"

    lib = authed.get("/api/readings").json()
    assert [x["id"] for x in lib] == [rid]
    assert authed.delete(f"/api/readings/{rid}").status_code == 204
    assert authed.get("/api/readings").json() == []


def test_readings_are_private(client):
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    pid = client.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    rid = client.post("/api/readings", json={"paper_id": pid}).json()["id"]
    client.post("/api/auth/logout")
    client.post("/api/auth/signup", json={"username": "sam", "password": "pass"})
    assert client.get(f"/api/readings/{rid}").status_code == 404
    assert client.get("/api/readings").json() == []


def test_figure_name_is_validated(authed):
    assert authed.get("/api/papers/1/figures/..%2F..%2Fsecret.png").status_code in (400, 404)


def test_plan_settings_flow_without_ai(authed):
    """With AI unavailable (tests have no key) plans fall back to the heuristic, end to end."""
    pid = authed.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    defaults = authed.get(f"/api/papers/{pid}/reading-defaults").json()
    assert defaults["goal"] == "main_idea" and defaults["time_budget"] == 30

    plan = authed.post(f"/api/papers/{pid}/plan-preview", json={"settings": defaults}).json()
    assert plan["source"] == "heuristic" and plan["items"][0]["section_id"] == "sec-1"

    plan["items"][0]["action"] = "skim"
    plan["source"] = "user"
    r = authed.post("/api/readings", json={"paper_id": pid, "settings": {**defaults, "time_budget": 15}, "plan": plan}).json()
    assert r["settings"]["time_budget"] == 15 and r["goal_text"] == "Get the main idea"
    saved = authed.get(f"/api/readings/{r['id']}/plan").json()
    assert saved["edited_by_user"] is True and saved["items"][0]["action"] == "skim"

    # Changing only an interaction setting doesn't replan.
    upd = authed.patch(f"/api/readings/{r['id']}/settings", json={"settings": {**r["settings"], "use_my_preferences": False, "overrides": {"answer_length": "long"}}}).json()
    assert upd["changed"] == {"plan": False, "render": False, "interaction": True} and upd["plan"] is None
    # Changing the goal replans (unless the user asked to keep an edited plan).
    keep = authed.patch(f"/api/readings/{r['id']}/settings", json={"settings": {**r["settings"], "goal": "how_it_works"}, "keep_edited_plan": True}).json()
    assert keep["changed"]["plan"] is True and keep["plan"] is None
    upd = authed.patch(f"/api/readings/{r['id']}/settings", json={"settings": {**r["settings"], "goal": "worth_reading"}}).json()
    assert upd["plan"]["version"] == 2 and upd["plan"]["edited_by_user"] is False


def test_topics_and_sample(authed):
    topics = authed.get("/api/topics").json()
    assert any(t["name"] == "Machine learning" for t in topics)
    assert authed.get("/api/preview/sample").json()["passage"]
    # original presentation needs no AI
    out = authed.post("/api/preview/sample/render", json={"presentation": "original"}).json()
    assert out["source"] == "original"


def test_arxiv_only_mode(authed, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "allowed_sources", ["arxiv"])
    assert authed.get("/api/papers/sources").json() == {"allowed": ["arxiv"]}
    r = authed.post("/api/papers/link", json={"link": "https://doi.org/10.1038/nature14539"})
    assert r.status_code == 400 and "only arXiv" in r.json()["detail"]
    assert authed.post("/api/papers/link", json={"link": "https://example.org/x.pdf"}).status_code == 400
    up = authed.post("/api/papers/upload", files={"file": ("a.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")})
    assert up.status_code == 403
    assert authed.post("/api/papers/link", json={"link": "10.48550/arXiv.1706.03762"}).status_code == 201  # arXiv DOI is fine
