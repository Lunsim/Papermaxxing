"""Reading-block rendering (PLAN.md §6.5, §6.7).

A render version is created when reading starts and whenever render-affecting settings
change. Each top-level section is generated lazily (when the reader gets near it) by a
small thread pool:

  original   : parsed paragraphs/figures as blocks (no LLM)
  expanded   : original blocks + AI asides after hard sentences   (LLM returns only the asides)
  summarized : AI rewrite; every sentence cites its source IDs; figures placed by the model
  skip (plan): a short AI note on what the section covers + the original text collapsed

Every generated sentence is validated: unknown source IDs are dropped (flag "no_source"),
numbers not found in the cited sources are flagged ("check_numbers").
"""

import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models import Paper, Reading, ReadingPlan, RenderSectionRow, RenderVersion, User, UserPrefs
from app.schemas.prefs import Preferences
from app.schemas.reading import EffectiveSettings, ReadingSettings
from app.schemas.render import Block, GenSentence, RenderOut, RenderSection, Term
from app.schemas.source import OrderItem, SourceDoc
from app.services import settings as settings_svc
from app.services import storage
from app.services.context import STYLE_TEXT, TaskContext, TaskSpec, register, run_task
from app.services.ingest.builder import split_sentences
from app.services.llm import client as llm
from app.services.llm.config import load_models_config

log = logging.getLogger(__name__)
# One section is written at a time (in the order requested); hard-word extraction runs separately.
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pm-render")
_terms_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pm-terms")
_terms_lock = threading.Lock()
_terms_running: set[int] = set()

RENDER_FIELDS = ("presentation", "familiarity", "goal", "goal_text", "explain_with", "explain_with_custom", "mark_hard_words")


# ---------------------------------------------------------------- section groups

@dataclass
class Group:
    id: str  # top-level section id
    title: str
    items: list[OrderItem] = field(default_factory=list)
    section_ids: list[str] = field(default_factory=list)
    sentence_ids: list[str] = field(default_factory=list)
    figure_ids: list[str] = field(default_factory=list)


def section_groups(source: SourceDoc) -> list[Group]:
    secs = {s.id: s for s in source.sections}
    pars = {p.id: p for p in source.paragraphs}
    figs = {f.id: f for f in source.figures}
    groups: list[Group] = []
    for item in source.order:
        if item.kind == "section":
            s = secs[item.id]
            if s.level <= 1 or not groups or s.id == "sec-front":
                groups.append(Group(id=s.id, title=f"{s.number} {s.title}" if s.number else s.title))
            groups[-1].section_ids.append(s.id)
        elif not groups:
            continue
        g = groups[-1]
        g.items.append(item)
        if item.kind == "paragraph":
            g.sentence_ids.extend(pars[item.id].sentence_ids)
        elif item.kind == "figure":
            g.figure_ids.append(item.id)
            g.sentence_ids.extend(figs[item.id].caption_sentence_ids)
    return groups


def group_text(group: Group, source: SourceDoc) -> str:
    secs = {s.id: s for s in source.sections}
    pars = {p.id: p for p in source.paragraphs}
    figs = {f.id: f for f in source.figures}
    sents = {s.id: s.text for s in source.sentences}
    out = []
    for item in group.items:
        if item.kind == "section":
            s = secs[item.id]
            out.append(f"\n### {s.number + ' ' if s.number else ''}{s.title}  (heading id: {s.id})")
        elif item.kind == "paragraph":
            p = pars[item.id]
            if p.kind != "footnote":
                out.append(" ".join(f"[{x}] {sents[x]}" for x in p.sentence_ids))
        else:
            f = figs[item.id]
            label = f.label or ("equation" if f.kind == "equation" else f.kind)
            cap = f.caption or ""
            out.append(f"[{f.id}: {label}] {cap}".strip())
    return "\n".join(out).strip()


# ---------------------------------------------------------------- task specs

class _RawSentence(BaseModel):
    text: str
    src: list[str]


class _Aside(BaseModel):
    after_sentence_id: str
    text: str
    src: list[str]


class _Asides(BaseModel):
    asides: list[_Aside]


class _SumBlock(BaseModel):
    kind: str  # heading | paragraph | key_points
    heading_section_id: str
    sentences: list[_RawSentence]
    show_figures: list[str]


class _Summary(BaseModel):
    blocks: list[_SumBlock]


class _Sentences(BaseModel):
    sentences: list[_RawSentence]


class _TermOut(BaseModel):
    term: str
    surface_forms: list[str]
    difficulty: int
    short_def: str
    first_sentence_id: str


class _Terms(BaseModel):
    terms: list[_TermOut]


def _style(ctx: TaskContext) -> str:
    e = ctx.eff
    if not e:
        return "plain words"
    styles = [STYLE_TEXT.get(x, x) for x in e.explain_with] + ([e.explain_with_custom] if e.explain_with_custom.strip() else [])
    return ", ".join(styles) or "plain words"


def _task_expanded(ctx: TaskContext, p: dict) -> str:
    limit = 2 if p["action"] == "skim" else 8
    return f"""Write explanatory asides for the section "{p['title']}". The reader will see EVERY original sentence of this section;
your asides appear right after the sentence they explain.
- Pick only sentences this reader would find hard, given their familiarity. Experts may need none.
- Each aside: at most 3 short sentences (under 60 words) of background, intuition or an example, using {_style(ctx)}. Do not repeat the sentence.
- after_sentence_id: the ID of the sentence the aside follows (must be one of this section's IDs).
- src: the sentence IDs the aside explains or relies on. Put IDs only in src, never in the prose text.
- At most {limit} asides.

SECTION:
{p['text']}"""


def _task_summarized(ctx: TaskContext, p: dict) -> str:
    if p["action"] == "skim":
        size = "3–5 key points in total (kind \"key_points\", one sentence per point)"
    else:
        size = "about half the original length, in short paragraphs (kind \"paragraph\")"
    return f"""Rewrite the section "{p['title']}" as a shorter, simpler version for this reader: {size}.
- Keep the subsection structure: start each kept subsection with a block of kind "heading" whose heading_section_id is that subsection's heading id
  (heading blocks have no sentences). Use heading_section_id "" for non-heading blocks.
- Every sentence must list src: the IDs of the original sentences it is based on (from this section). Put IDs only in src, never in prose. Keep numbers and names exact.
- Pitch it at the reader's familiarity; use {_style(ctx)}.
- show_figures: ids of figures/tables/equations from this section that should appear right after this block (each at most once), else [].

SECTION:
{p['text']}"""


def _task_skip_note(ctx: TaskContext, p: dict) -> str:
    return f"""The reader's plan skips the section "{p['title']}". In 1–2 short sentences, say what this section covers, so the reader knows what they're skipping.
Cite IDs from the section in src only, never in prose.

SECTION:
{p['text']}"""


def _task_expand_paragraph(ctx: TaskContext, p: dict) -> str:
    return f"""The reader clicked "Expand" on this paragraph from section "{p['title']}". Write 2–4 sentences that make it easier to understand:
background, intuition or an example, using {_style(ctx)}. Don't just restate it. Cite IDs (from the paragraph or elsewhere in the paper) only in src, never in prose.

PARAGRAPH:
{p['text']}"""


def _task_terms(ctx: TaskContext, p: dict) -> str:
    return """List up to 40 technical terms in this paper that some readers might not know (methods, jargon, metrics, acronyms).
- term: canonical name; surface_forms: the exact spellings used in the text (case-sensitive, as they appear), including the term itself.
- difficulty: 1 (common knowledge) to 5 (specialist).
- short_def: ONE plain sentence of at most 20 words: what it means in THIS paper (shown in a small popup).
- first_sentence_id: where it first appears.
Skip everyday words and the paper's own section titles."""


register(TaskSpec("render_expanded", _Asides, _task_expanded, schema_name="asides"))
register(TaskSpec("render_summarized", _Summary, _task_summarized, schema_name="summary"))
register(TaskSpec("summarize_skipped", _Sentences, _task_skip_note, schema_name="skip_note"))
register(TaskSpec("expand_paragraph", _Sentences, _task_expand_paragraph, schema_name="expansion"))
register(TaskSpec("extract_terms", _Terms, _task_terms, layers=("paper",), schema_name="terms"))


# ---------------------------------------------------------------- validation

_NUM = re.compile(r"\d+(?:[.,]\d+)?")
# Internal sentence IDs are metadata, not numerical claims or reader-facing prose.
_INLINE_SOURCE_IDS = re.compile(r"\[\s*S\d{4,}(?:\s*[,;]\s*S\d{4,})*\s*\]")


def _clean_generated_text(text: str) -> tuple[str, list[str]]:
    inline_ids = [sid for match in _INLINE_SOURCE_IDS.finditer(text) for sid in re.findall(r"S\d{4,}", match.group())]
    if not inline_ids:
        return text.strip(), []
    cleaned = _INLINE_SOURCE_IDS.sub("", text)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r" +([.,;:!?])", r"\1", cleaned).strip()
    return cleaned, inline_ids


def make_sentences(raw: list[_RawSentence], *, source_texts: dict[str, str], allowed: set[str], id_prefix: str) -> list[GenSentence]:
    out = []
    for i, r in enumerate(raw):
        text, inline_ids = _clean_generated_text(r.text)
        if not text:
            continue
        src = [x for x in dict.fromkeys(r.src + inline_ids) if x in source_texts]
        flags: list = []
        if not src:
            flags.append("no_source")
        basis = " ".join(source_texts[x] for x in src) if src else " ".join(source_texts[x] for x in allowed if x in source_texts)
        if any(n not in basis for n in _NUM.findall(text)):
            flags.append("check_numbers")
        out.append(GenSentence(id=f"{id_prefix}-{i}", text=text, src=src, flags=flags))
    return out


# ---------------------------------------------------------------- block assembly

class _Ids:
    def __init__(self, prefix: str):
        self.prefix, self.n = prefix, 0

    def __call__(self) -> str:
        self.n += 1
        return f"{self.prefix}-{self.n}"


def original_blocks(group: Group, source: SourceDoc, ids: _Ids) -> list[Block]:
    pars = {p.id: p for p in source.paragraphs}
    blocks = []
    for item in group.items:
        if item.kind == "section":
            blocks.append(Block(id=ids(), type="heading", section_id=item.id))
        elif item.kind == "paragraph":
            if pars[item.id].kind == "caption" or (pars[item.id].kind == "equation" and pars[item.id].figure_id):
                continue
            blocks.append(Block(id=ids(), type="original", paragraph_id=item.id))
        else:
            blocks.append(Block(id=ids(), type="figure", figure_id=item.id))
    return blocks


MAX_ASIDE_SENTENCES = 3


def expanded_blocks(group: Group, source: SourceDoc, ids: _Ids, asides: _Asides, texts: dict[str, str]) -> list[Block]:
    base = original_blocks(group, source, ids)
    sent_to_par = {x: p.id for p in source.paragraphs for x in p.sentence_ids}
    allowed = set(group.sentence_ids)
    by_par: dict[str, list[GenSentence]] = {}
    for i, a in enumerate(asides.asides):
        pid = sent_to_par.get(a.after_sentence_id) if a.after_sentence_id in allowed else None
        if pid is None:
            continue
        text = " ".join(split_sentences(a.text)[:MAX_ASIDE_SENTENCES])  # models sometimes ignore the length limit
        sents = make_sentences([_RawSentence(text=text, src=a.src or [a.after_sentence_id])], source_texts=texts, allowed=allowed, id_prefix=f"{ids.prefix}-x{i}")
        by_par.setdefault(pid, []).extend(sents)
    out: list[Block] = []
    for b in base:
        out.append(b)
        if b.type == "original" and b.paragraph_id in by_par:
            out.append(Block(id=ids(), type="expansion", after_paragraph_id=b.paragraph_id, sentences=by_par[b.paragraph_id]))
    return out


def summarized_blocks(group: Group, source: SourceDoc, ids: _Ids, summary: _Summary, texts: dict[str, str]) -> list[Block]:
    figs = {f.id: f for f in source.figures}
    allowed = set(group.sentence_ids)
    out: list[Block] = [Block(id=ids(), type="heading", section_id=group.id)]
    placed: set[str] = set()
    for i, sb in enumerate(summary.blocks):
        if sb.kind == "heading":
            if sb.heading_section_id in group.section_ids and sb.heading_section_id != group.id:
                out.append(Block(id=ids(), type="heading", section_id=sb.heading_section_id))
            continue
        sents = make_sentences(sb.sentences, source_texts=texts, allowed=allowed, id_prefix=f"{ids.prefix}-s{i}")
        if sents:
            out.append(Block(id=ids(), type="key_points" if sb.kind == "key_points" else "summary", sentences=sents))
        for fid in sb.show_figures:
            if fid in group.figure_ids and fid not in placed:
                placed.add(fid)
                out.append(Block(id=ids(), type="figure", figure_id=fid))
    for fid in group.figure_ids:  # labeled figures/tables the model didn't place: keep them at the end
        if fid not in placed and figs[fid].label:
            out.append(Block(id=ids(), type="figure", figure_id=fid))
    return out


# ---------------------------------------------------------------- render versions

def _prefs(db: Session, user_id: int) -> Preferences:
    row = db.scalars(select(UserPrefs).where(UserPrefs.user_id == user_id).order_by(UserPrefs.version.desc()).limit(1)).one()
    return Preferences.model_validate(row.data)


def _plan_actions(db: Session, reading_id: int) -> dict[str, str]:
    plan = db.scalars(select(ReadingPlan).where(ReadingPlan.reading_id == reading_id).order_by(ReadingPlan.version.desc()).limit(1)).first()
    return {i["section_id"]: i["action"] for i in (plan.data.get("items", []) if plan else [])}


def create_render_version(db: Session, reading: Reading) -> RenderVersion:
    source = storage.load_source(reading.paper_id)
    if source is None:
        raise ValueError("paper not parsed")
    prefs = _prefs(db, reading.user_id)
    eff = settings_svc.resolve(prefs, ReadingSettings.model_validate(reading.settings or {}))
    actions = _plan_actions(db, reading.id)
    last = db.scalars(select(RenderVersion).where(RenderVersion.reading_id == reading.id).order_by(RenderVersion.version.desc()).limit(1)).first()
    # The reading's own settings are kept too, so going back to this version can restore them.
    rv = RenderVersion(reading_id=reading.id, version=(last.version + 1) if last else 1,
                       settings_snapshot={**eff.model_dump(), "reading_settings": dict(reading.settings or {})}, plan_snapshot=actions)
    db.add(rv)
    db.flush()
    for i, g in enumerate(section_groups(source)):
        action = "skip" if g.id == "sec-front" else actions.get(g.id, "read")
        row = RenderSectionRow(render_version_id=rv.id, section_id=g.id, ord=i, action=action, collapsed=action == "skip")
        # Original presentation never needs an AI-written skip note.
        if g.id == "sec-front" or eff.presentation == "original":
            row.blocks = [b.model_dump() for b in original_blocks(g, source, _Ids(f"b{rv.id}-{g.id}"))]
            row.status = "ready"
        db.add(row)
    reading.current_render_version_id = rv.id
    db.commit()
    if eff.mark_hard_words and eff.ai_mode != "never":
        ensure_terms(reading.paper_id)
    if (load_models_config().get("render") or {}).get("strategy") == "eager":
        ensure_sections(rv.id, [g.id for g in section_groups(source)])
    return rv


def is_stale(db: Session, reading: Reading) -> bool:
    """Does the version being shown differ from what the reader's settings now ask for?
    (e.g. after "Back to previous version", or when defaults changed)."""
    rv = db.get(RenderVersion, reading.current_render_version_id) if reading.current_render_version_id else None
    if rv is None:
        return False
    snap = EffectiveSettings.model_validate(rv.settings_snapshot)
    now = settings_svc.resolve(_prefs(db, reading.user_id), ReadingSettings.model_validate(reading.settings or {}))
    return any(getattr(snap, f) != getattr(now, f) for f in RENDER_FIELDS if f != "mark_hard_words")


def current_render(db: Session, reading: Reading) -> RenderVersion:
    rv = db.get(RenderVersion, reading.current_render_version_id) if reading.current_render_version_id else None
    return rv or create_render_version(db, reading)


def ensure_sections(rv_id: int, section_ids: list[str], force_ai: bool = False) -> None:
    """Queue generation for sections that aren't ready yet (lazy rendering)."""
    with SessionLocal() as db:
        rows = db.scalars(select(RenderSectionRow).where(RenderSectionRow.render_version_id == rv_id, RenderSectionRow.section_id.in_(section_ids))).all()
        todo = []
        for row in rows:
            want_ai = force_ai and row.collapsed and row.section_id != "sec-front"
            if row.status in ("pending", "failed") or (want_ai and row.status == "ready"):
                row.status, row.error = "queued", None
                todo.append((row.id, want_ai))
        db.commit()
    for row_id, want_ai in todo:
        _pool.submit(_generate_safe, row_id, want_ai)


def _generate_safe(row_id: int, force_ai: bool) -> None:
    try:
        generate_section(row_id, force_ai)
    except Exception as e:  # noqa: BLE001
        log.exception("render section %s failed", row_id)
        from app.services.llm.providers.base import ProviderError

        msg = e.user_message if isinstance(e, ProviderError) else "Couldn't write this section. Try again."
        with SessionLocal() as db:
            row = db.get(RenderSectionRow, row_id)
            if row:
                row.status, row.error = "failed", msg
                db.commit()


def generate_section(row_id: int, force_ai: bool = False) -> None:
    with SessionLocal() as db:
        row = db.get(RenderSectionRow, row_id)
        rv = db.get(RenderVersion, row.render_version_id)
        reading = db.get(Reading, rv.reading_id)
        paper = db.get(Paper, reading.paper_id)
        prefs = _prefs(db, reading.user_id)
        row.status = "generating"
        db.commit()
        row_id, rv_id, section_id, action, collapsed = row.id, rv.id, row.section_id, row.action, row.collapsed
        eff = EffectiveSettings.model_validate(rv.settings_snapshot)
        user_id, reading_id = reading.user_id, reading.id
        db.expunge(paper)

    source = storage.load_source(paper.id)
    group = next(g for g in section_groups(source) if g.id == section_id)
    texts = {s.id: s.text for s in source.sentences}
    ids = _Ids(f"b{rv_id}-{group.id}")
    from app.services import memory  # what we know about the reader (no progress line: irrelevant for rewriting)

    ctx = TaskContext(paper=paper, source=source, prefs=prefs, eff=eff, user_id=user_id, reading_id=reading_id, trigger="prefetch",
                      memory=memory.context_text(user_id, None))
    params = {"title": group.title, "text": group_text(group, source), "action": action}
    error: str | None = None

    try:
        if eff.presentation == "original":
            blocks = original_blocks(group, source, ids)
            collapsed = False if force_ai else collapsed
        elif collapsed and not force_ai:
            note = run_task("summarize_skipped", ctx, params)
            sents = make_sentences(note.sentences, source_texts=texts, allowed=set(group.sentence_ids), id_prefix=f"{ids.prefix}-n")
            blocks = [Block(id=ids(), type="skip_note", section_id=group.id, sentences=sents)] + original_blocks(group, source, ids)
        elif eff.presentation == "expanded":
            blocks = expanded_blocks(group, source, ids, run_task("render_expanded", ctx, params), texts)
            collapsed = False
        elif eff.presentation == "summarized":
            blocks = summarized_blocks(group, source, ids, run_task("render_summarized", ctx, params), texts)
            collapsed = False
        else:
            blocks = original_blocks(group, source, ids)
            collapsed = False if force_ai else collapsed
    except llm.LLMUnavailable as e:
        blocks = ([Block(id=ids(), type="skip_note", section_id=group.id)] if collapsed else []) + original_blocks(group, source, ids)
        error = f"AI unavailable ({e}); showing the original text."

    with SessionLocal() as db:
        row = db.get(RenderSectionRow, row_id)
        keep_user = [b for b in row.blocks if b.get("origin") == "user"]  # "✦ Expand" asides survive
        merged = _merge_user_blocks([b.model_dump() for b in blocks], keep_user)
        row.blocks, row.status, row.error, row.collapsed = merged, "ready", error, collapsed
        db.commit()


def _merge_user_blocks(blocks: list[dict], user_blocks: list[dict]) -> list[dict]:
    for ub in user_blocks:
        idx = next((i for i, b in enumerate(blocks) if b.get("type") == "original" and b.get("paragraph_id") == ub.get("after_paragraph_id")), None)
        if idx is None:
            continue
        blocks.insert(idx + 1, ub)
    return blocks


def expand_paragraph(db: Session, rv: RenderVersion, paragraph_id: str, user: User) -> Block:
    reading = db.get(Reading, rv.reading_id)
    paper = db.get(Paper, reading.paper_id)
    source = storage.load_source(paper.id)
    par = next((p for p in source.paragraphs if p.id == paragraph_id), None)
    if par is None:
        raise ValueError("unknown paragraph")
    group = next(g for g in section_groups(source) if par.section_id in g.section_ids)
    texts = {s.id: s.text for s in source.sentences}
    eff = EffectiveSettings.model_validate(rv.settings_snapshot)
    ctx = TaskContext(paper=paper, source=source, prefs=_prefs(db, user.id), eff=eff, user_id=user.id, reading_id=reading.id)
    out = run_task("expand_paragraph", ctx, {"title": group.title, "text": " ".join(f"[{x}] {texts[x]}" for x in par.sentence_ids)})
    row = db.scalars(select(RenderSectionRow).where(RenderSectionRow.render_version_id == rv.id, RenderSectionRow.section_id == group.id)).one()
    n = sum(1 for b in row.blocks if b.get("origin") == "user")
    block = Block(
        id=f"b{rv.id}-{group.id}-u{n + 1}", type="expansion", after_paragraph_id=paragraph_id, origin="user",
        sentences=make_sentences(out.sentences, source_texts=texts, allowed=set(par.sentence_ids), id_prefix=f"b{rv.id}-{group.id}-u{n + 1}"),
    )
    row.blocks = _merge_user_blocks([b for b in row.blocks if b.get("id") != block.id], [block.model_dump()])
    db.commit()
    return block


def remove_user_block(db: Session, rv: RenderVersion, block_id: str) -> None:
    rows = db.scalars(select(RenderSectionRow).where(RenderSectionRow.render_version_id == rv.id)).all()
    for row in rows:
        if any(b.get("id") == block_id and b.get("origin") == "user" for b in row.blocks):
            row.blocks = [b for b in row.blocks if b.get("id") != block_id]
    db.commit()


# ---------------------------------------------------------------- hard words

# Versioned so a prompt change re-extracts terms (old files are simply ignored).
TERMS_FILE = "terms-v2.json"
TERMS_FAILED = "terms-v2.failed"


def _terms_path(paper_id: int):
    return storage.paper_dir(paper_id) / TERMS_FILE


def ensure_terms(paper_id: int) -> None:
    if _terms_path(paper_id).exists():
        return
    with _terms_lock:
        if paper_id in _terms_running:
            return
        _terms_running.add(paper_id)
    _terms_pool.submit(_extract_terms, paper_id)


def _strip_article(s: str) -> str:
    return re.sub(r"^(the|a|an)\s+", "", s.strip(), flags=re.I)


def _extract_terms(paper_id: int) -> None:
    try:
        with SessionLocal() as db:
            paper = db.get(Paper, paper_id)
            db.expunge(paper)
        source = storage.load_source(paper_id)
        out = run_task("extract_terms", TaskContext(paper=paper, source=source, trigger="background"))
        sids = {s.id for s in source.sentences}
        terms = [
            Term(term=t.term, surface_forms=[s for s in dict.fromkeys(_strip_article(x) for x in [t.term, *t.surface_forms]) if len(s) >= 2], short_def=t.short_def,
                 difficulty=max(1, min(5, t.difficulty)), first_sentence_id=t.first_sentence_id if t.first_sentence_id in sids else None).model_dump()
            for t in out.terms if t.term.strip()
        ]
        _terms_path(paper_id).write_text(json.dumps(terms))
    except llm.LLMUnavailable:
        pass
    except Exception:  # noqa: BLE001
        log.exception("term extraction failed for paper %s", paper_id)
        (storage.paper_dir(paper_id) / TERMS_FAILED).write_text("1")
    finally:
        with _terms_lock:
            _terms_running.discard(paper_id)


THRESHOLD = {"new": 2, "some": 3, "expert": 5}


def terms_for(paper_id: int, eff: EffectiveSettings, prefs: Preferences) -> tuple[list[Term], str]:
    if not eff.mark_hard_words or eff.ai_mode == "never":
        return [], "off"
    path = _terms_path(paper_id)
    if not path.exists():
        return [], "failed" if (storage.paper_dir(paper_id) / TERMS_FAILED).exists() else "pending"
    known = [t.topic.lower() for t in prefs.about.known_topics if t.level == "expert"]
    out = []
    for t in (Term.model_validate(x) for x in json.loads(path.read_text())):
        if t.difficulty < THRESHOLD[eff.familiarity]:
            continue
        if any(k in t.term.lower() or t.term.lower() in k for k in known):
            continue
        out.append(t)
    return out, "ready"


# ---------------------------------------------------------------- output

def _readable_block(raw: dict, source_texts: dict[str, str], allowed: set[str]) -> Block:
    """Repair legacy inline citations on read, without changing saved IDs or making API calls."""
    block = Block.model_validate(raw)
    for sentence in block.sentences:
        text, inline_ids = _clean_generated_text(sentence.text)
        if not inline_ids:
            continue
        sentence.text = text
        sentence.src = [sid for sid in dict.fromkeys(sentence.src + inline_ids) if sid in source_texts]
        basis = " ".join(source_texts[sid] for sid in sentence.src) if sentence.src else " ".join(
            source_texts[sid] for sid in allowed if sid in source_texts
        )
        sentence.flags = [flag for flag in sentence.flags if flag not in ("no_source", "check_numbers")]
        if not sentence.src:
            sentence.flags.append("no_source")
        if any(n not in basis for n in _NUM.findall(text)):
            sentence.flags.append("check_numbers")
    return block


def render_out(db: Session, reading: Reading, rv: RenderVersion) -> RenderOut:
    source = storage.load_source(reading.paper_id)
    groups = section_groups(source) if source else []
    titles = {g.id: g.title for g in groups}
    group_ids = {g.id: set(g.sentence_ids) for g in groups}
    source_texts = {sentence.id: sentence.text for sentence in source.sentences} if source else {}
    rows = db.scalars(select(RenderSectionRow).where(RenderSectionRow.render_version_id == rv.id).order_by(RenderSectionRow.ord)).all()
    prefs = _prefs(db, reading.user_id)
    snap = EffectiveSettings.model_validate(rv.settings_snapshot)
    now = settings_svc.resolve(prefs, ReadingSettings.model_validate(reading.settings or {}))
    stale = any(getattr(snap, f) != getattr(now, f) for f in RENDER_FIELDS if f != "mark_hard_words")
    # Older Original renders may contain generated skip notes or unfinished/error rows.
    if snap.presentation == "original":
        stale = stale or any(
            row.status != "ready" or row.error or any(block.get("type") == "skip_note" for block in row.blocks)
            for row in rows
        )
    prev = db.scalars(
        select(RenderVersion.id).where(RenderVersion.reading_id == reading.id, RenderVersion.version < rv.version).order_by(RenderVersion.version.desc()).limit(1)
    ).first()
    terms, terms_status = terms_for(reading.paper_id, now, prefs)
    if terms_status == "pending":
        ensure_terms(reading.paper_id)  # e.g. after a terms-prompt version bump, or a server restart mid-extraction
    return RenderOut(
        id=rv.id, version=rv.version, presentation=snap.presentation, familiarity=snap.familiarity, created_at=rv.created_at,
        stale=stale, previous_id=prev,
        sections=[
            RenderSection(section_id=r.section_id, title=titles.get(r.section_id, r.section_id), action=r.action, status=r.status,  # type: ignore[arg-type]
                          collapsed=r.collapsed, blocks=[_readable_block(b, source_texts, group_ids.get(r.section_id, set())) if source else Block.model_validate(b) for b in r.blocks], error=r.error)
            for r in rows
        ],
        terms=terms, terms_status=terms_status,  # type: ignore[arg-type]
    )
