from types import SimpleNamespace

import pytest

from app.schemas.prefs import Preferences
from app.schemas.reading import Plan, ReadingOverrides, ReadingSettings
from app.schemas.source import Paragraph, Section, Sentence, SourceDoc
from app.services import planning
from app.services import settings as S
from app.services.llm.schema import strict_schema


def make_source(paper_id=1) -> SourceDoc:
    titles = [("sec-abstract", None, "Abstract", 60), ("sec-1", "1", "Introduction", 400), ("sec-2", "2", "Related Work", 500),
              ("sec-3", "3", "Method", 1500), ("sec-3.1", "3.1", "Details", 900), ("sec-4", "4", "Experiments", 1200),
              ("sec-5", "5", "Conclusion", 200)]
    secs, pars, sents = [], [], []
    for i, (sid, num, title, words) in enumerate(titles):
        pid, xid = f"P{i:04d}", f"S{i:04d}"
        secs.append(Section(id=sid, number=num, title=title, level=(num.count(".") + 1) if num else 1, paragraph_ids=[pid]))
        pars.append(Paragraph(id=pid, section_id=sid, sentence_ids=[xid]))
        sents.append(Sentence(id=xid, paragraph_id=pid, text=" ".join(["word"] * words)))
    return SourceDoc(paper_id=paper_id, parser="test", page_count=8, sections=secs, paragraphs=pars, sentences=sents)


def test_resolve_uses_defaults_unless_overridden():
    prefs = Preferences()
    prefs.presentation.mode = "summarized"
    prefs.ai.answer_length = "long"
    s = ReadingSettings(goal="custom", goal_custom="  compare to RNNs ")
    eff = S.resolve(prefs, s)
    assert (eff.presentation, eff.answer_length, eff.goal_text) == ("summarized", "long", "compare to RNNs")
    s2 = s.model_copy(update={"use_my_preferences": False, "overrides": ReadingOverrides(presentation="expanded")})
    eff2 = S.resolve(prefs, s2)
    assert (eff2.presentation, eff2.answer_length) == ("expanded", "long")  # unset override falls back


def test_diff_classifies_changes():
    prefs = Preferences()
    base = ReadingSettings()
    assert S.diff(prefs, base, base.model_copy(update={"time_budget": 15})) == {"plan": True, "render": False, "interaction": False}
    off = base.model_copy(update={"use_my_preferences": False, "overrides": ReadingOverrides(presentation="expanded")})
    assert S.diff(prefs, base, off)["render"] is True
    longer = base.model_copy(update={"use_my_preferences": False, "overrides": ReadingOverrides(answer_length="long")})
    assert S.diff(prefs, base, longer) == {"plan": False, "render": False, "interaction": True}


def test_outline_rolls_up_subsections():
    out = planning.outline(make_source())
    method = next(o for o in out if o.id == "sec-3")
    assert method.words == 2400 and method.subsections == ["3.1 Details"]
    assert [o.id for o in out] == ["sec-abstract", "sec-1", "sec-2", "sec-3", "sec-4", "sec-5"]


@pytest.mark.parametrize("budget", [15, 30])
def test_heuristic_plan_fits_budget_and_keeps_abstract(budget):
    eff = S.resolve(Preferences(), ReadingSettings(goal="main_idea", familiarity="some", time_budget=budget))
    plan = planning.heuristic_plan(make_source(), eff)
    acts = {i.section_id: i.action for i in plan.items}
    assert acts["sec-abstract"] == "read" and acts["sec-2"] == "skip"
    assert plan.total_minutes <= budget * 1.1 + 1


def test_how_it_works_reads_the_method():
    eff = S.resolve(Preferences(), ReadingSettings(goal="how_it_works", familiarity="expert", time_budget=60))
    plan = planning.heuristic_plan(make_source(), eff)
    assert next(i for i in plan.items if i.section_id == "sec-3").action == "read"


def test_full_paper_goal_reads_every_section_without_ai(monkeypatch):
    eff = S.resolve(Preferences(), ReadingSettings(goal="full_paper", familiarity="some", time_budget=15))

    def should_not_generate(*args, **kwargs):
        raise AssertionError("full-paper mode must not call AI plan generation")

    monkeypatch.setattr(planning.llm, "generate", should_not_generate)
    plan = planning.compute_plan(SimpleNamespace(id=1), make_source(), eff, Preferences())

    assert plan.source == "heuristic"
    assert all(item.action == "read" and item.minutes == item.full_minutes for item in plan.items)
    assert plan.total_minutes == sum(item.full_minutes for item in plan.items)


def test_strict_schema_is_openai_compatible():
    schema = strict_schema(Plan)

    def walk(n):
        if isinstance(n, dict):
            assert "default" not in n
            if n.get("type") == "object" and "properties" in n:
                assert n["additionalProperties"] is False and set(n["required"]) == set(n["properties"])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)

    walk(schema)
