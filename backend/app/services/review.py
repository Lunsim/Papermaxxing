"""Review (PLAN.md §5.6, §6.9): Sum up, Quiz (3 at a time, spaced repetition), concepts, reminders.

Token use is kept low: the question / sum-up prompts reuse the cached PAPER layer and only
*name* the scope ("section §3 …", "the concept …", "the reader's goal: …"); they add no
extra text, no examples, and avoid duplicate questions by listing existing ones in ≤ 12 words each.
"""

import random
import re
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import QuizItem, Reading, ReadingPlan
from app.services.context import TaskContext, TaskSpec, register, run_task
from app.services.llm.client import LLMUnavailable
from app.services.llm.providers.base import ProviderError

QUESTIONS_PER_ROUND = 3


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


# ---------------------------------------------------------------- scopes

def scope_text(db: Session, reading: Reading, scope: str, source) -> str:
    if scope.startswith("section:"):
        sid = scope.split(":", 1)[1]
        sec = next((s for s in source.sections if s.id == sid), None)
        return f"section {sec.number + ' ' if sec and sec.number else ''}{sec.title if sec else sid} (heading id {sid}) and its subsections"
    if scope.startswith("concept:"):
        return f"the concept “{scope.split(':', 1)[1]}” as used in this paper"
    if scope == "goal":
        plan = db.scalars(select(ReadingPlan).where(ReadingPlan.reading_id == reading.id).order_by(ReadingPlan.version.desc()).limit(1)).first()
        goals = (plan.data.get("goal_items") if plan else None) or []
        return "the reader's goal: " + ("; ".join(goals) if goals else "the main idea of the paper")
    return "the whole paper"


def section_of(source, sentence_ids: list[str]) -> str | None:
    """Top-level section id for the first source sentence (to file questions under a section scope)."""
    if not source or not sentence_ids:
        return None
    sents = {s.id: s for s in source.sentences}
    pars = {p.id: p for p in source.paragraphs}
    s = sents.get(sentence_ids[0])
    return pars[s.paragraph_id].section_id if s else None


def in_scope(item: QuizItem, scope: str, source) -> bool:
    if scope == "paper" or item.scope == scope:
        return True
    if scope.startswith("section:"):
        sid = scope.split(":", 1)[1]
        sec = section_of(source, item.sources)
        return bool(sec) and (sec == sid or sec.startswith(sid + "."))
    return False


def _matching_sources(question: str, answer: str, explanation: str, source) -> list[str]:
    """Find the most relevant paper sentences for a quiz question."""
    if source is None:
        return []
    terms = {
        word.lower()
        for word in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", " ".join([question, answer, explanation]))
        if word.lower() not in {"that", "this", "with", "from", "which", "what", "does", "into", "when", "then", "than", "they", "their", "about", "would", "could"}
    }
    ranked = []
    for sentence in source.sentences:
        words = set(re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", sentence.text.lower()))
        score = len(terms & words)
        if score:
            ranked.append((score, sentence.id))
    ranked.sort(reverse=True)
    return [sentence_id for _, sentence_id in ranked[:2]]


def cite_existing_question(item: QuizItem, source) -> list[str]:
    """Find a useful source link for questions created before citations were required."""
    if item.sources or source is None:
        return list(item.sources or [])
    return _matching_sources(item.question, item.answer, item.explanation, source)


# ---------------------------------------------------------------- tasks

class _Q(BaseModel):
    question: str
    options: list[str]
    answer_index: int
    explanation: str
    src: list[str]


class _Qs(BaseModel):
    questions: list[_Q]


class _KeyPoint(BaseModel):
    text: str
    src: list[str]
    covered: bool


class _Compare(BaseModel):
    key_points: list[_KeyPoint]
    feedback: str


register(TaskSpec("quiz_generate", _Qs, lambda ctx, p: f"""Write {p['n']} multiple-choice review questions about {p['scope']}, for this reader.
Each: one clear question; 3 options, exactly one correct; answer_index; a one-sentence explanation; src = 1–3 supporting sentence IDs that directly justify the correct answer. src must never be empty.
Test understanding, not trivia. Don't repeat these existing questions: {p['existing'] or 'none'}.""", schema_name="questions"))

register(TaskSpec("summary_compare", _Compare, lambda ctx, p: f"""The reader summarized {p['scope']} in their own words (below).
key_points: the 3–5 most important points of {p['scope']}, each one sentence with src ids; covered = whether the reader's summary captures it.
feedback: one or two encouraging sentences on what they got right and what to revisit.

READER'S SUMMARY:
{p['text']}""", schema_name="summary_check"))


# ---------------------------------------------------------------- quiz rounds

def next_questions(db: Session, ctx: TaskContext, reading: Reading, scope: str, only_notes: bool, n: int = QUESTIONS_PER_ROUND, generate: bool = True) -> list[QuizItem]:
    """Due questions first, then never-answered ones, then (if needed) newly generated ones."""
    q = select(QuizItem).where(QuizItem.reading_id == reading.id)
    if only_notes:
        q = q.where(QuizItem.origin == "notes")
    items = [i for i in db.scalars(q) if in_scope(i, scope, ctx.source)]
    t = now()
    due = sorted([i for i in items if i.due_at is not None and _aware(i.due_at) <= t], key=lambda i: _aware(i.due_at))
    fresh = [i for i in items if i.due_at is None]
    picked = (due + fresh)[:n]
    if len(picked) < n and generate and not only_notes:
        existing = "; ".join(" ".join(i.question.split()[:12]) for i in items[-15:])
        try:
            out: _Qs = run_task("quiz_generate", ctx, {"n": n - len(picked), "scope": scope_text(db, reading, scope, ctx.source), "existing": existing})  # type: ignore[assignment]
        except (LLMUnavailable, ProviderError):
            if picked:
                return picked
            raise
        known = {s.id for s in ctx.source.sentences}
        for gq in out.questions:
            if not (2 <= len(gq.options) <= 5 and 0 <= gq.answer_index < len(gq.options)):
                continue
            sources = [x for x in gq.src if x in known] or _matching_sources(gq.question, gq.options[gq.answer_index], gq.explanation, ctx.source)
            if not sources:
                continue
            order = list(range(len(gq.options)))
            random.Random(gq.question).shuffle(order)  # models tend to put the answer first
            item = QuizItem(reading_id=reading.id, origin="auto", kind="mcq", question=gq.question, options=[gq.options[i] for i in order],
                            answer=gq.options[gq.answer_index], explanation=gq.explanation, sources=sources, scope=scope)
            db.add(item)
            picked.append(item)
        db.commit()
    return picked[:n]


def answer(db: Session, item: QuizItem, choice: int) -> bool:
    """Grade + SM-2-lite scheduling: right → interval grows (1, ~3, ~7… days); wrong → back to 1 day."""
    correct = 0 <= choice < len(item.options) and item.options[choice] == item.answer
    if correct:
        item.interval_days = 1.0 if item.interval_days < 1 else round(item.interval_days * item.ease, 1)
        item.ease = min(3.0, item.ease + 0.1)
    else:
        item.interval_days = 1.0
        item.ease = max(1.3, item.ease - 0.2)
    item.due_at = now() + timedelta(days=item.interval_days)
    item.times_answered += 1
    item.last_correct = correct
    db.commit()
    return correct


def due_count(db: Session, reading_id: int) -> int:
    t = now()
    return sum(1 for i in db.scalars(select(QuizItem).where(QuizItem.reading_id == reading_id, QuizItem.due_at.is_not(None))) if _aware(i.due_at) <= t)


def compare_summary(db: Session, ctx: TaskContext, reading: Reading, scope: str, text: str) -> _Compare:
    out: _Compare = run_task("summary_compare", ctx, {"scope": scope_text(db, reading, scope, ctx.source), "text": text[:4000]})  # type: ignore[assignment]
    known = {s.id for s in ctx.source.sentences}
    for k in out.key_points:
        k.src = [x for x in k.src if x in known]
    out.key_points = out.key_points[:5]
    return out

