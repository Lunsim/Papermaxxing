"""Previews that show the effect of settings before reading (PLAN.md §5.2, §5.4),
and the "✦ Ask Me" familiarity check.

- render_preview(): a passage (the paper's abstract, or the Preferences sample) in a
  chosen presentation: original / AI-expanded / AI-summarized.
- explain_preview(): a sample "Explain" answer for the Preferences page.
- familiarity_probe(): 3 quick questions on the paper's prerequisite concepts.

Results are cached in memory by input hash (they're deterministic enough for a preview).
"""

import hashlib
import json
import logging
import random
import threading

from pydantic import BaseModel

from app.schemas.reading import PreviewOut, PreviewRequest, PreviewSegment, ProbeOut, ProbeQuestion
from app.services.llm import client as llm
from app.services.llm.schema import strict_schema

log = logging.getLogger(__name__)

_cache: dict[str, BaseModel] = {}
_lock = threading.Lock()

STYLE_TEXT = {"plain": "plain everyday words", "examples": "concrete examples", "math": "precise math where it helps"}
LEVEL_TEXT = {
    "new": "new to this topic: explain background and jargon",
    "some": "somewhat familiar: explain only the less common ideas",
    "expert": "an expert: add very little, only genuinely subtle points",
}

# Original sample passage for the Preferences live preview (written for this app).
SAMPLE_TITLE = "A paper on attention-based language models"
SAMPLE_PASSAGE = (
    "We replace recurrent layers with self-attention, which relates every token in a sequence to every other token in a single step. "
    "Because these comparisons do not depend on each other, they can be computed in parallel, cutting training time substantially. "
    "To retain word order, we add positional encodings to the input embeddings. "
    "On two translation benchmarks, the resulting model outperforms prior systems while using a fraction of the compute."
)
SAMPLE_SELECTION = "To retain word order, we add positional encodings to the input embeddings."


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _style(req: PreviewRequest) -> str:
    styles = [STYLE_TEXT[s] for s in req.explain_with]
    if req.explain_with_custom.strip():
        styles.append(req.explain_with_custom.strip())
    return ", ".join(styles) or STYLE_TEXT["plain"]


class _Segments(BaseModel):
    segments: list[PreviewSegment]


RENDER_SYSTEM = """You adapt passages from research papers for a specific reader. English only.
Mode "expanded": keep EVERY original sentence word-for-word as kind "original", in order. After sentences this reader may
find hard, insert short kind "added" asides (1–2 sentences) giving background or intuition. Add nothing for easy sentences.
Mode "summarized": rewrite the passage as fewer, simpler sentences of kind "summary" (about half the length), keeping all key claims and numbers.
Pitch everything at the reader's familiarity and use their preferred style of explanation."""


def render_preview(passage: str, req: PreviewRequest, *, title: str = "", paper_id: int | None = None, user_id: int | None = None) -> PreviewOut:
    if req.presentation == "original" or not passage.strip():
        return PreviewOut(segments=[PreviewSegment(kind="original", text=passage)], source="original")
    key = _key("render", passage, req.model_dump())
    with _lock:
        if key in _cache:
            return _cache[key]  # type: ignore[return-value]
    prompt = (
        f"MODE: {req.presentation}\nREADER FAMILIARITY: {LEVEL_TEXT[req.familiarity]}\nEXPLAIN WITH: {_style(req)}\n"
        f"PAPER: {title}\n\nPASSAGE:\n{passage}"
    )
    try:
        res = llm.generate(
            "render_preview", system=RENDER_SYSTEM, user=prompt, schema=strict_schema(_Segments), schema_name="segments",
            ctx=llm.CallContext(trigger="user_action", user_id=user_id, paper_id=paper_id),
        )
        segs = [s for s in _Segments.model_validate(res.data).segments if s.text.strip()]
        out = PreviewOut(segments=segs, source="ai")
    except llm.LLMUnavailable as e:
        return PreviewOut(segments=[PreviewSegment(kind="original", text=passage)], source="unavailable", note=str(e))
    except Exception:  # noqa: BLE001
        log.exception("render_preview failed")
        return PreviewOut(segments=[PreviewSegment(kind="original", text=passage)], source="unavailable", note="Preview failed; showing the original.")
    with _lock:
        _cache[key] = out
    return out


EXPLAIN_LENGTH = {"short": "about 40 words", "medium": "about 100 words", "long": "about 200 words"}


class _Text(BaseModel):
    text: str


def explain_preview(length: str, req: PreviewRequest) -> str:
    """A sample Explain answer for the Preferences page (selection fixed)."""
    key = _key("explain", length, req.model_dump())
    with _lock:
        if key in _cache:
            return _cache[key].text  # type: ignore[attr-defined]
    res = llm.generate(
        "render_preview",
        system="You explain a selected sentence from a research paper to a reader. English only. No preamble.",
        user=(
            f"Length: {EXPLAIN_LENGTH.get(length, EXPLAIN_LENGTH['short'])}. Reader is {LEVEL_TEXT[req.familiarity]}. Explain with: {_style(req)}.\n\n"
            f"Passage: {SAMPLE_PASSAGE}\n\nSelected: \"{SAMPLE_SELECTION}\""
        ),
        schema=strict_schema(_Text), schema_name="explanation",
        ctx=llm.CallContext(trigger="user_action"),
    )
    text = _Text.model_validate(res.data).text.strip()
    with _lock:
        _cache[key] = _Text(text=text)
    return text


PROBE_SYSTEM = """You write a 3-question quick check of whether a reader already knows the background needed for a paper.
Pick the 3 most important prerequisite concepts (not the paper's own new contributions).
Each question: multiple choice with 3 options, exactly one correct, answerable in a few seconds, no trick questions.
explanation: one sentence explaining the right answer. English only."""


class _Probe(BaseModel):
    questions: list[ProbeQuestion]


def familiarity_probe(title: str, abstract: str, outline: str, *, paper_id: int, user_id: int | None = None) -> ProbeOut:
    key = _key("probe", paper_id)
    with _lock:
        if key in _cache:
            return _cache[key]  # type: ignore[return-value]
    res = llm.generate(
        "familiarity_probe", system=PROBE_SYSTEM,
        user=f"PAPER: {title}\n\nABSTRACT: {abstract}\n\nSECTIONS: {outline}",
        schema=strict_schema(_Probe), schema_name="quick_check",
        ctx=llm.CallContext(trigger="user_action", user_id=user_id, paper_id=paper_id),
    )
    qs = [_shuffled(q) for q in _Probe.model_validate(res.data).questions if 2 <= len(q.options) <= 5 and 0 <= q.answer_index < len(q.options)][:3]
    out = ProbeOut(questions=qs)
    with _lock:
        _cache[key] = out
    return out


def _shuffled(q: ProbeQuestion) -> ProbeQuestion:
    """Models tend to put the right answer first; shuffle (deterministically per question)."""
    rng = random.Random(q.question)
    order = list(range(len(q.options)))
    rng.shuffle(order)
    return q.model_copy(update={"options": [q.options[i] for i in order], "answer_index": order.index(q.answer_index)})


def level_from_score(correct: int, total: int) -> str:
    if total == 0:
        return "some"
    ratio = correct / total
    return "expert" if ratio >= 0.99 else "some" if ratio >= 0.5 else "new"
