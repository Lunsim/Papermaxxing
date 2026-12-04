"""Reading plans + goal fit (PLAN.md §6.5 compute_plan).

The LLM proposes a plan over the paper's top-level sections; we validate it
(known section ids, every section once, sane minutes, within budget). If AI is
unavailable or fails, a keyword-based heuristic plan is used instead.
"""

import logging
import re
from dataclasses import dataclass

from pydantic import BaseModel

from app.models import Paper
from app.schemas.prefs import Preferences
from app.schemas.reading import EffectiveSettings, GoalFit, Plan, PlanItem, Prereq
from app.schemas.source import SourceDoc
from app.services import settings as settings_svc
from app.services.llm import client as llm
from app.services.llm.schema import strict_schema

log = logging.getLogger(__name__)

WPM = {"new": 110, "some": 160, "expert": 220}  # careful academic reading speed
SKIM_FACTOR = 0.35
MIN_PER_FIGURE = 0.5


@dataclass
class OutlineSection:
    id: str
    title: str  # "3 Model Architecture"
    words: int
    figures: int
    first_sentences: str
    subsections: list[str]

    def minutes(self, familiarity: str) -> int:
        return max(1, round(self.words / WPM[familiarity] + self.figures * MIN_PER_FIGURE))


def outline(source: SourceDoc) -> list[OutlineSection]:
    """Top-level sections with their subsections' words rolled in."""
    sents = {s.id: s for s in source.sentences}
    pars = {p.id: p for p in source.paragraphs}
    figs_by_section: dict[str, int] = {}
    for f in source.figures:
        if f.section_id and f.kind != "equation":
            figs_by_section[f.section_id] = figs_by_section.get(f.section_id, 0) + 1

    out: list[OutlineSection] = []
    for sec in source.sections:
        if sec.id == "sec-front":
            continue
        words = sum(len(sents[x].text.split()) for pid in sec.paragraph_ids for x in pars[pid].sentence_ids if pars[pid].kind != "caption")
        label = f"{sec.number} {sec.title}" if sec.number else sec.title
        if sec.level <= 1 or not out:
            first = " ".join(sents[x].text for pid in sec.paragraph_ids[:1] for x in pars[pid].sentence_ids[:2])
            out.append(OutlineSection(sec.id, label, words, figs_by_section.get(sec.id, 0), first[:300], []))
        else:
            top = out[-1]
            top.words += words
            top.figures += figs_by_section.get(sec.id, 0)
            top.subsections.append(label)
    return out


# ---------------- heuristic fallback ----------------

_RULES: list[tuple[re.Pattern, dict[str, str]]] = [
    (re.compile(r"abstract", re.I), dict(main_idea="read", how_it_works="read", ideas_for_my_work="read", worth_reading="read")),
    (re.compile(r"introduction|overview", re.I), dict(main_idea="read", how_it_works="skim", ideas_for_my_work="read", worth_reading="read")),
    (re.compile(r"related work|background|prior work|preliminar", re.I), dict(main_idea="skip", how_it_works="optional", ideas_for_my_work="skim", worth_reading="skip")),
    (re.compile(r"conclusion|discussion|limitation|future", re.I), dict(main_idea="read", how_it_works="skim", ideas_for_my_work="read", worth_reading="read")),
    (re.compile(r"result|experiment|evaluation|benchmark", re.I), dict(main_idea="skim", how_it_works="skim", ideas_for_my_work="skim", worth_reading="read")),
    (re.compile(r"training|implementation|setup|hyperparam|details", re.I), dict(main_idea="skip", how_it_works="read", ideas_for_my_work="optional", worth_reading="skip")),
    (re.compile(r"appendix|supplementary|acknowledg", re.I), dict(main_idea="skip", how_it_works="optional", ideas_for_my_work="skip", worth_reading="skip")),
    (re.compile(r"method|model|approach|architecture|framework|algorithm", re.I), dict(main_idea="skim", how_it_works="read", ideas_for_my_work="read", worth_reading="skim")),
]
_DEFAULT = dict(main_idea="skim", how_it_works="read", ideas_for_my_work="skim", worth_reading="skim")
_WHY = {"read": "Key for your goal", "skim": "Skim for the gist", "optional": "If you have time", "skip": "Not needed for your goal"}


def _minutes_for(action: str, full: int) -> int:
    return {"read": full, "skim": max(1, round(full * SKIM_FACTOR)), "optional": full, "skip": 0}[action]


def _fit_budget(items: list[PlanItem], full: dict[str, int], budget: int) -> None:
    """Downgrade the biggest items until read+skim time fits the budget (60 = "1 hour+": generous)."""
    limit = budget * (1.6 if budget >= 60 else 1.1)
    protected = {i.section_id for i in items if re.search(r"abstract|conclusion", i.title, re.I)}

    def total() -> int:
        return sum(i.minutes for i in items if i.action in ("read", "skim"))

    for frm, to in (("read", "skim"), ("skim", "optional")):
        while total() > limit:
            cands = [i for i in items if i.action == frm and i.section_id not in protected]
            if not cands:
                break
            big = max(cands, key=lambda i: i.minutes)
            big.action = to  # type: ignore[assignment]
            big.minutes = _minutes_for(to, full[big.section_id])
            big.why = "Shortened to fit your time" if to == "skim" else "If you have time"


def heuristic_plan(source: SourceDoc, eff: EffectiveSettings, note: str = "") -> Plan:
    goal = eff.goal if eff.goal != "custom" else "main_idea"
    secs = outline(source)
    full = {s.id: s.minutes(eff.familiarity) for s in secs}
    items = []
    for s in secs:
        action = next((rule[goal] for pat, rule in _RULES if pat.search(s.title)), _DEFAULT[goal])
        items.append(PlanItem(section_id=s.id, title=s.title, action=action, minutes=_minutes_for(action, full[s.id]), full_minutes=full[s.id], why=_WHY[action]))  # type: ignore[arg-type]
    _fit_budget(items, full, eff.time_budget)
    return Plan(items=items, source="heuristic", total_minutes=_total(items), note=note)


def full_paper_plan(source: SourceDoc, eff: EffectiveSettings) -> Plan:
    """A deliberate full read: no AI planning or time-budget reductions."""
    items = [
        PlanItem(section_id=s.id, title=s.title, action="read", minutes=s.minutes(eff.familiarity), full_minutes=s.minutes(eff.familiarity), why="Read the full paper")
        for s in outline(source)
    ]
    return Plan(items=items, source="heuristic", total_minutes=_total(items), note="All sections are set to read.")


def _total(items: list[PlanItem]) -> int:
    return sum(i.minutes for i in items if i.action in ("read", "skim"))


# ---------------- AI plan ----------------

class _LLMItem(BaseModel):
    section_id: str
    action: str  # validated below
    minutes: int
    why: str


class _LLMPlan(BaseModel):
    items: list[_LLMItem]
    prereqs: list[Prereq]
    goal_items: list[str]
    goal_fit: GoalFit


SYSTEM = """You help students plan how to read a research paper.
Given the reader, their goal for this paper, their familiarity with the topic, their time budget and the paper's outline, return a plan.
Rules:
- One item per section, using exactly the given section ids, in the given order.
- action: "read" (central to the goal), "skim" (get the gist), "optional" (only if time remains), "skip" (not needed).
- minutes: time for that action at this reader's speed; use the given full-read estimate (skim ≈ a third of it; skip = 0; optional = full estimate).
- The sum of minutes over read+skim items should fit the time budget (60 means "1 hour or more": be generous).
- Always read the abstract. why: one short sentence (at most 8 words), specific to this reader's goal.
- prereqs: 0–4 concepts this reader should know before starting (fewer for experts), each with a short why.
- goal_items: 2–4 short, checkable outcomes for this goal.
- goal_fit: score 0–1 for how well this paper can serve the goal and the reader's question; list what it addresses and what it does not.
  If score < 0.6, message is one friendly sentence warning what the paper may not answer; otherwise "".
Use plain English."""


def _user_prompt(paper: Paper, source: SourceDoc, eff: EffectiveSettings, prefs: Preferences) -> str:
    lines = [
        f"READER: {settings_svc.profile_text(prefs)}",
        f"GOAL FOR THIS PAPER: {eff.goal_text}",
        f"FAMILIARITY WITH THIS TOPIC: {eff.familiarity}",
        f"TIME BUDGET: {eff.time_budget} minutes",
    ]
    if eff.find_out:
        lines.append(f"WANTS TO FIND OUT: {eff.find_out}")
    lines += ["", f"PAPER: {paper.title or source.title or 'Untitled'}"]
    if paper.tldr:
        lines.append(f"TLDR: {paper.tldr}")
    if paper.abstract or source.abstract:
        lines.append(f"ABSTRACT: {paper.abstract or source.abstract}")
    lines += ["", "OUTLINE (id | title | full-read minutes for this reader | subsections | opening):"]
    for s in outline(source):
        subs = "; ".join(s.subsections[:8])
        lines.append(f"- {s.id} | {s.title} | {s.minutes(eff.familiarity)} min | {subs} | {s.first_sentences[:200]}")
    return "\n".join(lines)


def compute_plan(paper: Paper, source: SourceDoc, eff: EffectiveSettings, prefs: Preferences, *, user_id: int | None = None, reading_id: int | None = None) -> Plan:
    if eff.goal == "full_paper":
        return full_paper_plan(source, eff)
    try:
        res = llm.generate(
            "compute_plan",
            system=SYSTEM,
            user=_user_prompt(paper, source, eff, prefs),
            schema=strict_schema(_LLMPlan),
            schema_name="reading_plan",
            ctx=llm.CallContext(trigger="user_action", user_id=user_id, paper_id=paper.id, reading_id=reading_id),
        )
        return _validate(_LLMPlan.model_validate(res.data), source, eff)
    except llm.LLMUnavailable as e:
        return heuristic_plan(source, eff, note=f"AI plan unavailable ({e}). Showing a quick rule-based plan.")
    except Exception:  # noqa: BLE001
        log.exception("compute_plan failed; using heuristic plan")
        return heuristic_plan(source, eff, note="The AI plan failed, so this is a quick rule-based plan.")


def _validate(raw: _LLMPlan, source: SourceDoc, eff: EffectiveSettings) -> Plan:
    secs = outline(source)
    full = {s.id: s.minutes(eff.familiarity) for s in secs}
    by_id = {i.section_id: i for i in raw.items}
    fallback = {i.section_id: i for i in heuristic_plan(source, eff).items}
    items: list[PlanItem] = []
    for s in secs:
        got = by_id.get(s.id)
        if got is None or got.action not in ("read", "skim", "optional", "skip"):
            items.append(fallback[s.id])
            continue
        action = "read" if re.search(r"abstract", s.title, re.I) else got.action
        cap = max(1, round(full[s.id] * 1.5))
        minutes = 0 if action == "skip" else min(max(got.minutes, 1), cap)
        items.append(PlanItem(section_id=s.id, title=s.title, action=action, minutes=minutes, full_minutes=full[s.id], why=_one_sentence(got.why)))  # type: ignore[arg-type]
    _fit_budget(items, full, eff.time_budget)
    fit = raw.goal_fit
    fit.score = min(max(fit.score, 0.0), 1.0)
    if fit.score >= 0.6:
        fit.message = ""
    return Plan(
        items=items,
        prereqs=raw.prereqs[:4],
        goal_items=[g for g in raw.goal_items if g.strip()][:4],
        goal_fit=fit,
        source="ai",
        total_minutes=_total(items),
    )


def _one_sentence(text: str) -> str:
    """Keep compact plan rationales to one displayable sentence."""
    text = " ".join(text.split())[:160]
    match = re.search(r"[.!?](?:\s|$)", text)
    return text[: match.end()].strip() if match else text
