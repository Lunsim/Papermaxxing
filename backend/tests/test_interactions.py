import base64
import json
from io import BytesIO

import pytest
from PIL import Image

from app.api import papers as papers_api
from app.core.config import get_settings
from app.services import storage
from app.services.interactions import clean_citations
from app.services.llm import client as llm

from .test_papers import fake_ingest
from .test_rendering import make_source


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for chunk in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in chunk.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
def reading(client, monkeypatch):
    monkeypatch.setattr(papers_api, "_start_ingest", lambda pid, pdf_url=None: fake_ingest(pid, None, pdf_url))
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    pid = client.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    storage.save_source(make_source(pid))
    return client.post("/api/readings", json={"paper_id": pid}).json()["id"]


ANCHOR = {"kind": "sentences", "sentence_ids": ["S0003"], "quote": "We reach 28.4 BLEU."}


def test_clean_citations_drops_unknown_ids():
    text, cited = clean_citations("A [S0001]. B [S0002, S9999]. C [S9999]. D [S0001–S0003].", {"S0001", "S0002", "S0003"})
    assert text == "A [S0001]. B [S0002]. C . D [S0001, S0003]."
    assert cited == ["S0001", "S0002", "S0003"]


def test_highlights_and_notes_crud(client, reading):
    h = client.post(f"/api/readings/{reading}/highlights", json={"anchor": ANCHOR}).json()
    assert client.get(f"/api/readings/{reading}/highlights").json()[0]["anchor"]["sentence_ids"] == ["S0003"]
    assert client.delete(f"/api/highlights/{h['id']}").status_code == 204
    assert client.post(f"/api/readings/{reading}/highlights", json={"anchor": {**ANCHOR, "sentence_ids": []}}).status_code == 400

    n = client.post(f"/api/readings/{reading}/notes", json={"anchor": ANCHOR, "label": "question", "body": "Why 28.4?"}).json()
    assert n["label"] == "question" and n["anchor"]["quote"] == ANCHOR["quote"]
    general = client.patch(f"/api/notes/{n['id']}", json={"label": "general"}).json()
    assert general["label"] == "general"
    assert "## General · §1 Intro" in client.get(f"/api/readings/{reading}/notes/export.md").text
    n2 = client.patch(f"/api/notes/{n['id']}", json={"label": "key_idea", "body": "BLEU 28.4"}).json()
    assert (n2["label"], n2["body"]) == ("key_idea", "BLEU 28.4")
    md = client.get(f"/api/readings/{reading}/notes/export.md").text
    assert "## Key idea · §1 Intro" in md and "> We reach 28.4 BLEU." in md and "BLEU 28.4" in md
    acc = client.post(f"/api/notes/{n['id']}/accept-refine", json={"body": "Better note"}).json()
    assert acc["body"] == "Better note" and acc["previous_body"] == "BLEU 28.4"
    assert client.delete(f"/api/notes/{n['id']}").status_code == 204


def test_notes_are_private(client, reading):
    n = client.post(f"/api/readings/{reading}/notes", json={"body": "mine"}).json()
    client.post("/api/auth/logout")
    client.post("/api/auth/signup", json={"username": "sam", "password": "pass"})
    assert client.patch(f"/api/notes/{n['id']}", json={"body": "hacked"}).status_code == 404
    assert client.get(f"/api/readings/{reading}/notes").status_code == 404


def test_explain_streams_and_saves_a_thread(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    r = client.post(f"/api/readings/{reading}/explain", json={"anchor": ANCHOR, "controls": {"length": "long", "external": False}})
    events = parse_sse(r.text)
    kinds = [e for e, _ in events]
    assert kinds[0] == "meta" and "delta" in kinds and kinds[-1] == "done"
    done = events[-1][1]
    assert done["citations"]["paper"]  # fake cites a sentence from the prompt context
    tid = events[0][1]["thread_id"]

    t = client.get(f"/api/threads/{tid}").json()
    assert t["kind"] == "explain" and t["anchor"]["sentence_ids"] == ["S0003"]
    assert [m["role"] for m in t["messages"]] == ["user", "assistant"]
    assert t["messages"][1]["status"] == "done" and t["messages"][1]["controls"]["length"] == "long"

    # Quick action in the same thread
    r2 = client.post(f"/api/threads/{tid}/messages", json={"content": "", "variant": "simpler"})
    assert parse_sse(r2.text)[-1][0] == "done"
    assert len(client.get(f"/api/threads/{tid}").json()["messages"]) == 4


def test_ask_threads_are_listed_for_continuity(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    client.post(f"/api/readings/{reading}/ask", json={"question": "What is the main claim?"})
    client.post(f"/api/readings/{reading}/ask", json={"question": "How is BLEU computed?", "anchor": ANCHOR})
    threads = client.get(f"/api/readings/{reading}/threads").json()
    assert [t["title"] for t in threads] == ["How is BLEU computed?", "What is the main claim?"]
    assert all(t["message_count"] == 2 for t in threads)
    assert client.get(f"/api/readings/{reading}/threads", params={"q": "BLEU"}).json()[0]["title"] == "How is BLEU computed?"
    assert client.post(f"/api/readings/{reading}/ask", json={"question": "  "}).status_code == 400


def test_figure_ask_crops_original_pixels_and_retains_region_on_followup(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    paper_id = client.get(f"/api/readings/{reading}").json()["paper"]["id"]
    source = storage.load_source(paper_id)
    source.figures[0].image = "fig-1.png"
    storage.save_source(source)
    original = Image.new("RGB", (80, 40), "red")
    original.paste("blue", (20, 10, 70, 30))
    original.save(storage.figures_dir(paper_id) / "fig-1.png")

    captured = []
    fake_stream = llm.PROVIDERS["fake"].stream

    def capture(*args, user, **kwargs):
        captured.append(user)
        yield from fake_stream(*args, user=user, **kwargs)

    monkeypatch.setattr(llm.PROVIDERS["fake"], "stream", capture)
    region = {"left": 0.25, "top": 0.25, "right": 0.875, "bottom": 0.75}
    anchor = {"kind": "figure", "figure_id": "fig-1", "figure_region": region}
    result = client.post(f"/api/readings/{reading}/ask", json={"question": "Which part is this?", "anchor": anchor})
    events = parse_sse(result.text)
    assert events[-1][0] == "done"
    thread_id = events[0][1]["thread_id"]
    assert client.get(f"/api/threads/{thread_id}").json()["anchor"]["figure_region"] == region
    reply = client.post(f"/api/threads/{thread_id}/messages", json={"content": "What does it show?"})
    assert parse_sse(reply.text)[-1][0] == "done"

    assert len(captured) == 2
    for prompt in captured:
        images = [p for p in prompt if p["type"] == "input_image"]
        assert len(images) == 2
        for image, expected in zip(images, (original, original.crop((20, 10, 70, 30))), strict=True):
            data = base64.b64decode(image["image_url"].split(",", 1)[1])
            with Image.open(BytesIO(data)) as decoded:
                assert decoded.size == expected.size
                assert decoded.tobytes() == expected.tobytes()

    bad_anchor = {**anchor, "figure_region": {**region, "right": 0.1}}
    bad = client.post(f"/api/readings/{reading}/ask", json={"question": "Which part?", "anchor": bad_anchor})
    assert bad.status_code == 422

    missing = {**anchor, "figure_id": "missing"}
    reply = client.post(f"/api/readings/{reading}/ask", json={"question": "Which part?", "anchor": missing})
    assert parse_sse(reply.text)[-1][1]["detail"].startswith("The figure image is unavailable.")
    assert len(captured) == 2


def test_ai_unavailable_is_a_clear_error(client, reading):
    r = client.post(f"/api/readings/{reading}/explain", json={"anchor": ANCHOR})
    assert r.status_code == 503 and "AI unavailable" in r.json()["detail"]


def test_definitions_are_cached(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    d1 = client.get(f"/api/readings/{reading}/definitions", params={"term": "BLEU", "level": "new"}).json()
    assert d1["level"] == "new" and d1["term"] == "BLEU"
    calls_before = client.get("/api/dev/models").json()
    n_before = next(t["calls"] for t in calls_before["tasks"] if t["task"] == "define_short")
    client.get(f"/api/readings/{reading}/definitions", params={"term": "bleu", "level": "new"})
    n_after = next(t["calls"] for t in client.get("/api/dev/models").json()["tasks"] if t["task"] == "define_short")
    assert n_after == n_before  # served from cache
    assert client.post("/api/feedback", json={"target_type": "definition", "target_id": "BLEU", "value": "not_helpful", "reason": "too_technical"}).status_code == 201
    assert client.get(f"/api/readings/{reading}/definitions", params={"term": "BLEU", "level": "easy"}).status_code == 400


def test_explain_more_about_a_term_is_an_explain_thread(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    anchor = {"kind": "term", "term": "BLEU", "quote": "BLEU", "sentence_ids": ["S0003"]}
    events = parse_sse(client.post(f"/api/readings/{reading}/explain", json={"anchor": anchor}).text)
    assert events[-1][0] == "done"
    t = client.get(f"/api/threads/{events[0][1]['thread_id']}").json()
    assert t["kind"] == "explain" and t["anchor"]["kind"] == "term" and t["title"] == "“BLEU”"


def test_refine_and_questions_with_fake_ai(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    n = client.post(f"/api/readings/{reading}/notes", json={"anchor": ANCHOR, "body": "bleu is 28"}).json()
    out = client.post(f"/api/notes/{n['id']}/refine").json()
    assert set(out) == {"refined", "changes", "corrections"}
    q = client.post(f"/api/readings/{reading}/notes/questions", json={}).json()
    assert q == {"created": 0}  # fake model returns no questions; the flow still works
    empty = client.post(f"/api/readings/{reading}/notes", json={"body": ""}).json()
    assert client.post(f"/api/notes/{empty['id']}/refine").status_code == 400


def test_explain_a_whole_figure(client, reading, monkeypatch):
    from app.services.interactions import local_context

    monkeypatch.setattr(get_settings(), "llm_fake", True)
    anchor = {"kind": "figure", "figure_id": "fig-1", "quote": "Figure 1", "sentence_ids": ["S0005"]}
    ctx_text = local_context(make_source(1), __import__("app.schemas.interaction", fromlist=["Anchor"]).Anchor(**anchor))
    assert "FIGURE 1" in ctx_text.upper() and "CAPTION" in ctx_text
    events = parse_sse(client.post(f"/api/readings/{reading}/explain", json={"anchor": anchor}).text)
    assert events[-1][0] == "done"
    t = client.get(f"/api/threads/{events[0][1]['thread_id']}").json()
    assert t["anchor"]["kind"] == "figure" and t["anchor"]["figure_id"] == "fig-1"


def test_web_sources_require_opt_in_and_are_saved(client, reading, monkeypatch):
    from app.services.llm.providers.base import LLMResult

    monkeypatch.setattr(get_settings(), "llm_fake", True)
    calls = []
    url = "https://www.nist.gov/example"

    def reply(*args, tools, **kwargs):
        calls.append(tools)
        yield "done", LLMResult(text="Answer", data={"web": [{"url": url, "title": "NIST source"}]})

    monkeypatch.setattr(llm.PROVIDERS["fake"], "stream", reply)
    endpoint = f"/api/readings/{reading}/ask"
    paper_only = parse_sse(client.post(endpoint, json={"question": "About the paper?"}).text)[-1][1]
    assert paper_only["citations"]["web"] == []
    assert paper_only["citations"]["web_status"] is None

    question = "Are there any sources for this claim?"
    events = parse_sse(client.post(endpoint, json={"question": question, "controls": {"external": True}}).text)
    annotated = events[-1][1]["citations"]
    assert annotated["web"] == [{"url": url, "title": "NIST source"}]
    assert annotated["web_status"] == "cited"
    thread = client.get(f"/api/threads/{events[0][1]['thread_id']}").json()
    assert thread["messages"][-1]["citations"] == annotated
    assert calls == [None, [{"type": "web_search", "query": question}]]


def test_quick_actions_override_conflicting_depth_for_one_answer(client, reading, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    start = client.post(f"/api/readings/{reading}/explain", json={"anchor": ANCHOR})
    thread_id = parse_sse(start.text)[0][1]["thread_id"]
    for shortcut, selected in [("simpler", "technical"), ("technical", "intuitive")]:
        response = client.post(f"/api/threads/{thread_id}/messages", json={
            "content": "", "variant": shortcut, "controls": {"depth": selected},
        })
        assert parse_sse(response.text)[-1][0] == "done"
    messages = client.get(f"/api/threads/{thread_id}").json()["messages"]
    assert messages[-3]["controls"]["depth"] == "intuitive"
    assert messages[-1]["controls"]["depth"] == "technical"
