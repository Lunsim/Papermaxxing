"""ContextBuilder + run_task (PLAN.md §6.2, §6.3).

Every AI feature is a TaskSpec: which context layers it needs, its task instructions and
its output schema. run_task() assembles the prompt in a fixed, cache-friendly order:

  instructions : SYSTEM (identical for every task → shared prompt-cache prefix)
  input[0]     : PAPER layer — full sentence-tagged text (identical for every call on a paper)
  input[1]     : READER layer — profile + effective settings for this reading
  input[2…]    : later layers (memory, threads — M4/M6) and the TASK block (varies)

then calls the model configured for the task, validates the structured output and returns it.
Usage/cost is recorded by llm.generate.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.models import Paper
from app.schemas.prefs import Preferences
from app.schemas.reading import EffectiveSettings
from app.schemas.source import SourceDoc
from app.services import settings as settings_svc
from app.services.llm import client as llm
from app.services.llm.schema import strict_schema

SYSTEM = """You are Papermaxxing, a reading companion that adapts research papers for one specific reader.
The paper is given with sentence IDs like [S0412]. Ground every statement in the paper and cite sentence IDs exactly as given; never invent IDs.
Keep numbers, names and claims faithful to the paper. Write in clear, plain English. Follow the TASK at the end of the input."""

FULL_TEXT_WORD_LIMIT = 20_000  # above this, the paper layer carries an outline + the local section only

STYLE_TEXT = {"plain": "plain everyday words", "examples": "concrete examples", "math": "precise math where it helps"}
LEVEL_TEXT = {
    "new": "new to this topic — explain background and jargon",
    "some": "somewhat familiar — explain only the less common ideas",
    "expert": "an expert — add only genuinely subtle points",
}

_paper_text_cache: dict[tuple[int, int], str] = {}
_lock = threading.Lock()


def paper_text(paper: Paper, source: SourceDoc) -> str:
    """The PAPER layer. Built once per paper and kept byte-identical across calls (prompt caching)."""
    key = (paper.id, len(source.sentences))
    with _lock:
        if key in _paper_text_cache:
            return _paper_text_cache[key]
    sents = {s.id: s.text for s in source.sentences}
    pars = {p.id: p for p in source.paragraphs}
    secs = {s.id: s for s in source.sections}
    figs = {f.id: f for f in source.figures}
    long = source.word_count > FULL_TEXT_WORD_LIMIT
    lines = [f"PAPER: {paper.title or source.title or 'Untitled'}"]
    if paper.tldr:
        lines.append(f"TLDR: {paper.tldr}")
    lines.append("")
    lines.append("OUTLINE ONLY (paper is long; the relevant section is given in the TASK):" if long else "FULL TEXT:")
    for item in source.order:
        if item.kind == "section":
            s = secs[item.id]
            lines.append(f"\n{'#' * max(1, s.level + 1)} {s.number + ' ' if s.number else ''}{s.title}  ({s.id})")
        elif item.kind == "paragraph" and not long:
            p = pars[item.id]
            if p.kind == "footnote":
                continue
            lines.append(" ".join(f"[{x}] {sents[x]}" for x in p.sentence_ids))
        elif item.kind == "figure" and not long:
            f = figs[item.id]
            if f.kind == "equation":
                continue
            cap = " ".join(f"[{x}] {sents[x]}" for x in f.caption_sentence_ids) or (f.caption or "")
            lines.append(f"[{f.id}: {f.label or f.kind}] {cap}")
    text = "\n".join(lines)
    with _lock:
        _paper_text_cache[key] = text
    return text


@dataclass
class TaskContext:
    paper: Paper
    source: SourceDoc
    prefs: Preferences | None = None
    eff: EffectiveSettings | None = None
    user_id: int | None = None
    reading_id: int | None = None
    trigger: str = "user_action"
    memory: str = ""  # compact memory + progress line (memory.context_text), filled by the caller

    def reader_text(self) -> str:
        if not self.prefs or not self.eff:
            return "READER: a general academic reader."
        e = self.eff
        styles = [STYLE_TEXT.get(x, x) for x in e.explain_with] + ([e.explain_with_custom] if e.explain_with_custom.strip() else [])
        lines = [
            f"READER: {settings_svc.profile_text(self.prefs)}",
            f"Familiarity with this paper's topic: {LEVEL_TEXT[e.familiarity]}.",
            f"Goal for this paper: {e.goal_text}.",
            f"Prefers explanations with: {', '.join(styles) or 'plain everyday words'}.",
            f"Default answer length: {e.answer_length}; technical depth: {e.technical_depth}.",
        ]
        if e.find_out:
            lines.append(f"Wants to find out: {e.find_out}")
        if self.memory:
            lines.append(self.memory)
        return "\n".join(lines)


@dataclass
class TaskSpec:
    name: str  # also the key in config/models.yaml
    output: type[BaseModel]
    task: Callable[[TaskContext, dict], str]  # builds the TASK block
    layers: tuple[str, ...] = ("paper", "reader")
    schema_name: str = "output"
    _schema: dict | None = field(default=None, repr=False)

    @property
    def schema(self) -> dict:
        if self._schema is None:
            self._schema = strict_schema(self.output)
        return self._schema


REGISTRY: dict[str, TaskSpec] = {}


def register(spec: TaskSpec) -> TaskSpec:
    REGISTRY[spec.name] = spec
    return spec


def build_input(spec: TaskSpec, ctx: TaskContext, params: dict) -> list[dict]:
    parts: list[str] = []
    if "paper" in spec.layers:
        parts.append(paper_text(ctx.paper, ctx.source))
    if "reader" in spec.layers:
        parts.append(ctx.reader_text())
    parts.append("TASK:\n" + spec.task(ctx, params))
    return [{"type": "input_text", "text": p} for p in parts]


def run_task(name: str, ctx: TaskContext, params: dict | None = None) -> BaseModel:
    spec = REGISTRY[name]
    params = params or {}
    res = llm.generate(
        name,
        system=SYSTEM,
        user=build_input(spec, ctx, params),
        schema=spec.schema,
        schema_name=spec.schema_name,
        ctx=llm.CallContext(trigger=ctx.trigger, user_id=ctx.user_id, paper_id=ctx.paper.id, reading_id=ctx.reading_id),
    )
    return spec.output.model_validate(res.data)
