import json
import time

import pytest
from sqlalchemy import select

from app.api import papers as papers_api
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Reading, RenderSectionRow
from app.schemas.prefs import Preferences
from app.schemas.reading import ReadingSettings
from app.schemas.source import Figure, OrderItem, Paragraph, Section, Sentence, SourceDoc
from app.services import rendering
from app.services import settings as settings_svc
from app.services import storage, term_personalization
from app.services.llm.providers.base import LLMResult
from app.services.rendering import _Aside, _Asides, _Ids, _RawSentence, _Summary, _SumBlock

from .test_papers import fake_ingest


def make_source(paper_id: int) -> SourceDoc:
    secs = [
        Section(id="sec-abstract", title="Abstract", level=1, paragraph_ids=["P0001"]),
        Section(id="sec-1", number="1", title="Intro", level=1, paragraph_ids=["P0002"]),
        Section(id="sec-1.1", number="1.1", title="Detail", level=2, paragraph_ids=["P0003", "P0004"]),
        Section(id="sec-2", number="2", title="Related", level=1, paragraph_ids=["P0005"]),
    ]
    pars = [
        Paragraph(id="P0001", section_id="sec-abstract", sentence_ids=["S0001"]),
        Paragraph(id="P0002", section_id="sec-1", sentence_ids=["S0002", "S0003"]),
        Paragraph(id="P0003", section_id="sec-1.1", sentence_ids=["S0004"]),
        Paragraph(id="P0004", section_id="sec-1.1", kind="caption", figure_id="fig-1", sentence_ids=["S0005"]),
        Paragraph(id="P0005", section_id="sec-2", sentence_ids=["S0006"]),
    ]
    texts = {"S0001": "We study tiny models.", "S0002": "Models got big.", "S0003": "We reach 28.4 BLEU.",
             "S0004": "Attention mixes tokens.", "S0005": "Figure 1: the model.", "S0006": "Others did RNNs."}
    sents = [Sentence(id=k, paragraph_id=next(p.id for p in pars if k in p.sentence_ids), text=v) for k, v in texts.items()]
    figs = [Figure(id="fig-1", kind="figure", label="Figure 1", section_id="sec-1.1", caption="Figure 1: the model.", caption_sentence_ids=["S0005"])]
    order = [OrderItem(kind=k, id=i) for k, i in [("section", "sec-abstract"), ("paragraph", "P0001"), ("section", "sec-1"), ("paragraph", "P0002"),
                                                  ("section", "sec-1.1"), ("paragraph", "P0003"), ("figure", "fig-1"), ("section", "sec-2"), ("paragraph", "P0005")]]
    return SourceDoc(paper_id=paper_id, parser="test", page_count=2, sections=secs, paragraphs=pars, sentences=sents, figures=figs, order=order, word_count=20)


def test_section_groups_roll_up_subsections():
    groups = rendering.section_groups(make_source(1))
    assert [g.id for g in groups] == ["sec-abstract", "sec-1", "sec-2"]
    g1 = groups[1]
    assert g1.section_ids == ["sec-1", "sec-1.1"] and g1.figure_ids == ["fig-1"]
    assert g1.sentence_ids == ["S0002", "S0003", "S0004", "S0005"]
    assert "heading id: sec-1.1" in rendering.group_text(g1, make_source(1))


def test_make_sentences_validates_sources_and_numbers():
    texts = {s.id: s.text for s in make_source(1).sentences}
    out = rendering.make_sentences(
        [_RawSentence(text="They reach 28.4 BLEU.", src=["S0003"]),
         _RawSentence(text="They reach 99 BLEU.", src=["S0003", "S9999"]),
         _RawSentence(text="Made up.", src=["S9999"])],
        source_texts=texts, allowed={"S0002", "S0003"}, id_prefix="g",
    )
    assert out[0].flags == [] and out[0].src == ["S0003"]
    assert out[1].src == ["S0003"] and out[1].flags == ["check_numbers"]  # unknown id dropped, number not in source
    assert out[2].src == [] and "no_source" in out[2].flags


def test_inline_citations_are_not_displayed_or_treated_as_numbers():
    texts = {"S0144": "We reach 28.4 BLEU.", "S0145": "We use a baseline."}
    raw = [
        _RawSentence(text="They reach 28.4 BLEU [S0144].", src=["S0144"]),
        _RawSentence(text="They use a baseline [S0145; S0144].", src=[]),
        _RawSentence(text="They reach 99 BLEU [S0144].", src=[]),
        _RawSentence(text="Unknown [S9999].", src=[]),
        _RawSentence(text="Prior work [12] uses a baseline [S0145].", src=[]),
    ]
    out = rendering.make_sentences(raw, source_texts=texts, allowed=set(texts), id_prefix="g")
    assert out[0].text == "They reach 28.4 BLEU." and out[0].flags == []
    assert out[1].text == "They use a baseline." and out[1].src == ["S0145", "S0144"]
    assert out[1].flags == []
    assert out[2].flags == ["check_numbers"]
    assert out[3].src == [] and out[3].flags == ["no_source"]
    assert "[12]" in out[4].text

    # A previously cached explanation should also be repaired without regenerating it.
    legacy = {"id": "b", "type": "expansion", "sentences": [
        {"id": "old", "text": raw[0].text, "src": ["S0144"], "flags": ["check_numbers"]},
        {"id": "old2", "text": raw[2].text, "src": ["S0144"], "flags": ["check_numbers"]},
    ]}
    block = rendering._readable_block(legacy, texts, set(texts))
    assert block.sentences[0].id == "old" and block.sentences[0].text == out[0].text
    assert block.sentences[0].flags == []
    assert block.sentences[1].flags == ["check_numbers"]
    assert legacy["sentences"][0]["text"] == raw[0].text


def test_expanded_inserts_asides_after_paragraphs():
    src = make_source(1)
    g = rendering.section_groups(src)[1]
    texts = {s.id: s.text for s in src.sentences}
    asides = _Asides(asides=[_Aside(after_sentence_id="S0003", text="BLEU measures overlap.", src=["S0003"]),
                             _Aside(after_sentence_id="S0006", text="Wrong section.", src=[])])
    blocks = rendering.expanded_blocks(g, src, _Ids("b"), asides, texts)
    kinds = [(b.type, b.paragraph_id or b.after_paragraph_id or b.section_id or b.figure_id) for b in blocks]
    assert kinds == [("heading", "sec-1"), ("original", "P0002"), ("expansion", "P0002"), ("heading", "sec-1.1"), ("original", "P0003"), ("figure", "fig-1")]


def test_summarized_keeps_headings_and_places_figures():
    src = make_source(1)
    g = rendering.section_groups(src)[1]
    texts = {s.id: s.text for s in src.sentences}
    summary = _Summary(blocks=[
        _SumBlock(kind="paragraph", heading_section_id="", sentences=[_RawSentence(text="Models are big.", src=["S0002"])], show_figures=[]),
        _SumBlock(kind="heading", heading_section_id="sec-1.1", sentences=[], show_figures=[]),
        _SumBlock(kind="heading", heading_section_id="sec-2", sentences=[], show_figures=[]),  # not in this group: ignored
        _SumBlock(kind="key_points", heading_section_id="", sentences=[_RawSentence(text="Attention mixes.", src=["S0004"])], show_figures=["fig-1", "fig-9"]),
    ])
    blocks = rendering.summarized_blocks(g, src, _Ids("b"), summary, texts)
    assert [b.type for b in blocks] == ["heading", "summary", "heading", "key_points", "figure"]
    assert blocks[2].section_id == "sec-1.1" and blocks[4].figure_id == "fig-1"


# ---------------- API flow with the fake LLM ----------------

@pytest.fixture
def paper_with_source(client, monkeypatch):
    monkeypatch.setattr(papers_api, "_start_ingest", lambda pid, pdf_url=None: fake_ingest(pid, None, pdf_url))
    client.post("/api/auth/signup", json={"username": "alex", "password": "pass"})
    pid = client.post("/api/papers/link", json={"link": "1706.03762"}).json()["id"]
    storage.save_source(make_source(pid))
    return pid


def wait_ready(client, rv_id, section_ids, reading_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/readings/{reading_id}/render").json()
        st = {s["section_id"]: s["status"] for s in r["sections"]}
        if all(st[s] in ("ready", "failed") for s in section_ids):
            return r
        time.sleep(0.05)
    raise AssertionError(f"not ready: {st}")


def test_original_mode_is_ready_immediately_and_skips_collapse(client, paper_with_source, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    plan = client.post(f"/api/papers/{paper_with_source}/plan-preview", json={"settings": {}}).json()
    plan["items"] = [{**i, "action": "skip" if i["section_id"] == "sec-2" else "read"} for i in plan["items"]]
    rid = client.post("/api/readings", json={"paper_id": paper_with_source, "plan": plan}).json()["id"]
    render = client.get(f"/api/readings/{rid}/render").json()
    assert render["presentation"] == "original" and render["version"] == 1
    st = {s["section_id"]: (s["status"], s["collapsed"]) for s in render["sections"]}
    assert st["sec-1"] == ("ready", False) and st["sec-2"] == ("ready", True)
    assert render["stale"] is False
    sec2 = next(s for s in render["sections"] if s["section_id"] == "sec-2")
    assert [b["type"] for b in sec2["blocks"]] == ["heading", "original"]

    # Simulate an unfinished skipped section from an old Original render.
    with SessionLocal() as db:
        row = db.scalars(select(RenderSectionRow).where(
            RenderSectionRow.render_version_id == render["id"], RenderSectionRow.section_id == "sec-2"
        )).one()
        row.status, row.blocks = "pending", []
        db.commit()
    assert client.get(f"/api/readings/{rid}/render").json()["stale"] is True

    original_run_task = rendering.run_task

    def no_automatic_render(task, *args, **kwargs):
        assert task not in {"summarize_skipped", "render_expanded", "render_summarized"}
        return original_run_task(task, *args, **kwargs)

    monkeypatch.setattr(rendering, "run_task", no_automatic_render)
    client.post(f"/api/renders/{render['id']}/ensure", json={"section_ids": ["sec-2"]})
    result = wait_ready(client, render["id"], ["sec-2"], rid)
    sec2 = next(s for s in result["sections"] if s["section_id"] == "sec-2")
    assert sec2["status"] == "ready" and sec2["collapsed"] is True
    assert [b["type"] for b in sec2["blocks"]] == ["heading", "original"]
    assert result["stale"] is False


def test_presentation_change_creates_new_version_and_revert(client, paper_with_source, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    reading = client.post("/api/readings", json={"paper_id": paper_with_source}).json()
    rid = reading["id"]
    v1 = client.get(f"/api/readings/{rid}/render").json()
    s = {**reading["settings"], "use_my_preferences": False, "overrides": {"presentation": "summarized"}}
    upd = client.patch(f"/api/readings/{rid}/settings", json={"settings": s}).json()
    assert upd["changed"]["render"] is True and upd["render_version_id"]
    v2 = client.get(f"/api/readings/{rid}/render").json()
    assert v2["version"] == 2 and v2["presentation"] == "summarized" and v2["previous_id"] == v1["id"]
    assert all(sec["status"] == "pending" for sec in v2["sections"])
    client.post(f"/api/renders/{v2['id']}/ensure", json={"section_ids": ["sec-1"]})
    r = wait_ready(client, v2["id"], ["sec-1"], rid)
    sec1 = next(x for x in r["sections"] if x["section_id"] == "sec-1")
    assert sec1["blocks"][0]["type"] == "heading"  # fake summary is empty -> heading + labeled figure kept
    assert any(b["type"] == "figure" for b in sec1["blocks"])
    # Back to the previous version
    back = client.post(f"/api/renders/{v1['id']}/activate").json()
    assert back["version"] == 1 and client.get(f"/api/readings/{rid}/render").json()["version"] == 1


def test_expand_paragraph_saves_user_block(client, paper_with_source, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    rid = client.post("/api/readings", json={"paper_id": paper_with_source}).json()["id"]
    rv = client.get(f"/api/readings/{rid}/render").json()
    block = client.post(f"/api/renders/{rv['id']}/expand", json={"paragraph_id": "P0002"}).json()
    assert block["type"] == "expansion" and block["origin"] == "user" and block["after_paragraph_id"] == "P0002"
    sec1 = next(s for s in client.get(f"/api/readings/{rid}/render").json()["sections"] if s["section_id"] == "sec-1")
    types = [b["type"] for b in sec1["blocks"]]
    assert types[:3] == ["heading", "original", "expansion"]
    assert client.delete(f"/api/renders/{rv['id']}/blocks/{block['id']}").status_code == 204
    sec1 = next(s for s in client.get(f"/api/readings/{rid}/render").json()["sections"] if s["section_id"] == "sec-1")
    assert "expansion" not in [b["type"] for b in sec1["blocks"]]


def test_no_ai_falls_back_to_original(client, paper_with_source):
    reading = client.post("/api/readings", json={"paper_id": paper_with_source}).json()
    s = {**reading["settings"], "use_my_preferences": False, "overrides": {"presentation": "expanded"}}
    client.patch(f"/api/readings/{reading['id']}/settings", json={"settings": s})
    rv = client.get(f"/api/readings/{reading['id']}/render").json()
    client.post(f"/api/renders/{rv['id']}/ensure", json={"section_ids": ["sec-1"]})
    r = wait_ready(client, rv["id"], ["sec-1"], reading["id"])
    sec1 = next(x for x in r["sections"] if x["section_id"] == "sec-1")
    assert sec1["status"] == "ready" and "AI unavailable" in sec1["error"]
    assert [b["type"] for b in sec1["blocks"]][:2] == ["heading", "original"]


def test_choosing_current_setting_after_revert_rerenders(client, paper_with_source, monkeypatch):
    """Back to an old version, then pick the presentation your settings already have: it must re-render."""
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    reading = client.post("/api/readings", json={"paper_id": paper_with_source}).json()
    rid = reading["id"]
    v1 = client.get(f"/api/readings/{rid}/render").json()  # original
    summ = {**reading["settings"], "use_my_preferences": False, "overrides": {"presentation": "summarized"}}
    client.patch(f"/api/readings/{rid}/settings", json={"settings": summ})
    orig = {**summ, "overrides": {"presentation": "original"}}
    client.patch(f"/api/readings/{rid}/settings", json={"settings": orig})  # v3 original
    v2 = client.get(f"/api/readings/{rid}/render").json()["previous_id"]
    client.post(f"/api/renders/{v2}/activate")  # showing summarized again, and its settings are restored
    assert client.get(f"/api/readings/{rid}/render").json()["stale"] is False
    upd = client.patch(f"/api/readings/{rid}/settings", json={"settings": orig}).json()
    assert upd["render_version_id"] is not None
    assert client.get(f"/api/readings/{rid}/render").json()["presentation"] == "original"
    del v1



def test_back_to_previous_version_restores_its_settings(client, paper_with_source, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    reading = client.post("/api/readings", json={"paper_id": paper_with_source}).json()
    rid = reading["id"]
    summ = {**reading["settings"], "use_my_preferences": False, "overrides": {"presentation": "summarized"}}
    client.patch(f"/api/readings/{rid}/settings", json={"settings": summ})
    orig = {**summ, "overrides": {"presentation": "original"}}
    client.patch(f"/api/readings/{rid}/settings", json={"settings": orig})
    prev = client.get(f"/api/readings/{rid}/render").json()["previous_id"]
    client.post(f"/api/renders/{prev}/activate")
    assert client.get(f"/api/readings/{rid}").json()["settings"]["overrides"]["presentation"] == "summarized"
    assert client.get(f"/api/readings/{rid}/render").json()["stale"] is False


def test_changed_defaults_flag_stale_and_rerender_uses_original(client, paper_with_source, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    prefs = client.get("/api/me/prefs").json()["data"]
    prefs["presentation"]["mode"] = "expanded"
    assert client.put("/api/me/prefs", json=prefs).status_code == 200
    rid = client.post("/api/readings", json={"paper_id": paper_with_source}).json()["id"]
    old = client.get(f"/api/readings/{rid}/render").json()
    assert old["presentation"] == "expanded" and not old["stale"]
    prefs["presentation"]["mode"] = "original"
    assert client.put("/api/me/prefs", json=prefs).status_code == 200
    assert client.get(f"/api/readings/{rid}/render").json()["stale"] is True
    new = client.post(f"/api/readings/{rid}/render").json()
    assert new["presentation"] == "original" and not new["stale"]
    assert new["previous_id"] == old["id"]
    assert all(s["status"] == "ready" for s in new["sections"])


def test_glossary_personalization_uses_background_and_reuses_results(monkeypatch, tmp_path):
    reading = Reading(id=31, user_id=61, paper_id=51)
    glossary = [
        {"term": "Query vector", "surface_forms": ["query vector"], "short_def": "What a token looks for.", "difficulty": 4},
        {"term": "Positional encoding", "surface_forms": ["positional encoding"], "short_def": "Represents token order.", "difficulty": 4},
        {"term": "Vector", "surface_forms": ["vector"], "short_def": "A list of numbers.", "difficulty": 2},
    ]
    path = tmp_path / "terms.json"
    path.write_text(json.dumps(glossary))
    monkeypatch.setattr(rendering, "_terms_path", lambda paper_id: path)
    monkeypatch.setattr(term_personalization, "_pending", set())
    monkeypatch.setattr(term_personalization, "_results", type(term_personalization._results)())
    jobs = []
    monkeypatch.setattr(term_personalization._pool, "submit", lambda fn, *args: jobs.append((fn, args)))

    def classify(task, *, user, **kwargs):
        payload = json.loads(user)
        assert task == "filter_known_terms"
        assert payload["background"]["known_topics"] == [{"topic": "Attention", "level": "expert"}]
        assert payload["glossary"][0]["term"] == "Query vector"
        return LLMResult(text="", data={"known_ids": [0, -1, 99]})

    monkeypatch.setattr(term_personalization.llm, "generate", classify)

    def result(prefs, settings=None):
        eff = settings_svc.resolve(prefs, settings or ReadingSettings())
        terms, status = rendering.terms_for(reading, eff, prefs)
        return [t.term for t in terms], status

    prefs = Preferences(about={"known_topics": [{"topic": "Attention", "level": "expert"}]})
    assert result(Preferences()) == (["Query vector", "Positional encoding"], "ready")
    assert result(prefs) == (["Query vector", "Positional encoding"], "pending")
    assert result(prefs) == (["Query vector", "Positional encoding"], "pending")
    (worker, args), = jobs
    worker(*args)
    assert result(prefs) == (["Positional encoding"], "ready")
    assert result(prefs, ReadingSettings(familiarity="new")) == (["Positional encoding", "Vector"], "ready")
    assert len(jobs) == 1

    changed = prefs.model_copy(deep=True)
    changed.about.known_topics[0].level = "some"
    assert result(changed) == (["Query vector", "Positional encoding"], "pending")
    assert len(jobs) == 2
    changed.ai.mode = "never"
    assert result(changed) == ([], "off")
