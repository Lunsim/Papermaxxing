"""Explain / Ask / definitions / note helpers (PLAN.md §6.6).

All prompts are built from the same layers as rendering (context.py): the PAPER layer
(cached prefix), the READER layer, then interaction-specific layers:
  - earlier conversations: summaries of recent threads on this paper (continuity)
  - local context: the selected sentences with their neighbours and section
  - this conversation so far
  - the TASK (with the per-answer controls)
Answers cite paper sentences as [S0412]; unknown ids are removed before saving.
"""

import base64
import json
import logging
import random
import re
from io import BytesIO
from math import ceil, floor
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

from PIL import Image
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal, utcnow
from app.models import Message, Note, Paper, QuizItem, Reading, Thread
from app.schemas.interaction import Anchor, Controls, RefineCorrection
from app.schemas.prefs import Preferences
from app.schemas.reading import EffectiveSettings, ReadingSettings
from app.schemas.source import SourceDoc
from app.services import settings as settings_svc
from app.services import storage
from app.services.context import SYSTEM, STYLE_TEXT, TaskContext, TaskSpec, paper_text, register, run_task
from app.services.llm import client as llm
from app.services.llm.providers.base import ProviderError

log = logging.getLogger(__name__)
_bg = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pm-bg")

LENGTH_WORDS = {"short": 60, "medium": 150, "long": 300}
DEPTH_TEXT = {
    "intuitive": "intuitive — avoid formulas and jargon, use analogies",
    "standard": "standard — clear, with key terms explained",
    "technical": "technical — precise terminology and math where useful",
}
_CITE = re.compile(r"\[(S\d{4}(?:\s*(?:,|–|-|to)\s*S\d{4})*)\]")
_SID = re.compile(r"S\d{4}")


class FigureRegionUnavailable(Exception):
    """The stored figure could not be cropped for this conversation."""


# ---------------------------------------------------------------- context helpers

def load_ctx(db: Session, reading: Reading, user_id: int, trigger: str = "user_action") -> TaskContext:
    from app.models import UserPrefs

    paper = db.get(Paper, reading.paper_id)
    source = storage.load_source(paper.id)
    row = db.scalars(select(UserPrefs).where(UserPrefs.user_id == user_id).order_by(UserPrefs.version.desc()).limit(1)).one()
    prefs = Preferences.model_validate(row.data)
    eff = settings_svc.resolve(prefs, ReadingSettings.model_validate(reading.settings or {}))
    from app.services import memory, progress

    mem = memory.context_text(user_id, paper.id, progress.progress_line(db, reading))
    return TaskContext(paper=paper, source=source, prefs=prefs, eff=eff, user_id=user_id, reading_id=reading.id, trigger=trigger, memory=mem)


def resolve_controls(c: Controls, eff: EffectiveSettings) -> dict:
    return {
        "length": c.length or eff.answer_length,
        "depth": c.depth or eff.technical_depth,
        "style": list(c.style if c.style is not None else eff.explain_with) or ["plain"],
        "style_custom": c.style_custom if c.style_custom is not None else eff.explain_with_custom,
        "external": c.external is True,
    }


def controls_text(ctl: dict) -> str:
    styles = [STYLE_TEXT.get(s, s) for s in ctl["style"]] + ([ctl["style_custom"]] if ctl.get("style_custom") else [])
    return (
        f"Length: about {LENGTH_WORDS[ctl['length']]} words. Depth: {DEPTH_TEXT[ctl['depth']]}. "
        f"Explain with: {', '.join(styles)}."
    )


def local_context(source: SourceDoc, anchor: Anchor | None) -> str:
    if anchor is None or anchor.kind == "paper":
        return "THE READER IS ASKING ABOUT: the whole paper."
    sents = source.sentences
    pos = {s.id: i for i, s in enumerate(sents)}
    pars = {p.id: p for p in source.paragraphs}
    secs = {s.id: s for s in source.sections}
    ids = [x for x in anchor.sentence_ids if x in pos]
    lines = []
    if anchor.kind == "figure" and anchor.figure_id:
        fig = next((f for f in source.figures if f.id == anchor.figure_id), None)
        if fig:
            mentions = [s for s in sents if s.id in set(fig.referenced_by_sentence_ids)][:4]
            label = f"{fig.label or fig.kind.upper()} ({fig.id})"
            if anchor.figure_region is not None:
                lines.append(f"THE READER SELECTED A REGION OF {label}. Focus on the selected crop. "
                             "Use the full figure and caption for context.")
            else:
                lines.append(f"THE READER IS ASKING ABOUT {label}. The image is attached.")
            if fig.caption:
                lines.append(f"CAPTION: {' '.join(f'[{x}] ' + sents[pos[x]].text for x in fig.caption_sentence_ids) or fig.caption}")
            if fig.table_markdown:
                lines.append("TABLE CONTENT:\n" + fig.table_markdown[:3000])
            if mentions:
                lines.append("WHERE THE TEXT MENTIONS IT:\n" + "\n".join(f"[{s.id}] {s.text}" for s in mentions))
            return "\n".join(lines)
    if anchor.kind == "term" and anchor.term:
        lines.append(f"THE READER WANTS TO UNDERSTAND THE TERM: “{anchor.term}”")
    if anchor.quote:
        lines.append(f"THE READER SELECTED: “{anchor.quote[:800]}”")
    if ids:
        lo, hi = max(0, min(pos[x] for x in ids) - 2), min(len(sents), max(pos[x] for x in ids) + 3)
        sec = secs.get(pars[sents[lo].paragraph_id].section_id)
        label = f"{sec.number + ' ' if sec and sec.number else ''}{sec.title if sec else ''}".strip()
        lines.append(f"FROM SECTION: {label}")
        lines.append("NEARBY TEXT (selected sentences marked »):")
        for s in sents[lo:hi]:
            lines.append(f"{'» ' if s.id in ids else '  '}[{s.id}] {s.text}")
    return "\n".join(lines) or "THE READER IS ASKING ABOUT: the whole paper."


def earlier_conversations(db: Session, reading_id: int, exclude: int | None) -> str:
    rows = db.scalars(
        select(Thread).where(Thread.reading_id == reading_id, Thread.summary.is_not(None), Thread.id != (exclude or 0))
        .order_by(Thread.updated_at.desc()).limit(3)
    ).all()
    if not rows:
        return ""
    return "EARLIER CONVERSATIONS ABOUT THIS PAPER (for continuity; don't repeat them unless asked):\n" + "\n".join(f"- {t.title}: {t.summary}" for t in rows)


HISTORY_TURNS = 6  # older turns are covered by the thread summary
HISTORY_CHARS = 700  # per earlier answer; keeps long answers from dominating the prompt


def history_text(messages: list[Message], limit: int = HISTORY_TURNS) -> str:
    recent = [m for m in messages if m.status == "done" or m.role == "user"][-limit:]
    if not recent:
        return ""
    def clip(m: Message) -> str:
        return m.content if m.role == "user" or len(m.content) <= HISTORY_CHARS else m.content[:HISTORY_CHARS] + "…"
    return "THIS CONVERSATION SO FAR:\n" + "\n".join(f"{'Reader' if m.role == 'user' else 'You'}: {clip(m)}" for m in recent)


ANSWER_RULES = """Rules: answer for this reader (their familiarity, goal and preferred style).
References: cite the paper sparingly — at most one reference per paragraph of your answer, placed at the end of that paragraph,
pointing to the 1–2 most relevant sentences, written as [S0412] or [S0412, S0413]. Skip references for general background.
If the paper doesn't answer the question, say so plainly.{web}
Use short paragraphs or a short list. No preamble."""
WEB_RULE = (
    "\nThe reader opted into web search. Use the supplied search results or the live search tool for relevant outside context. "
    "Distinguish outside context from the paper. Cite the sources you use, and omit outside claims when no sources support them."
)
WEB_SYSTEM = """You are Papermaxxing, a reading companion for research papers.
Use live web results for any outside context, as the reader requested. Cite those sources.
Ground any claims about the paper in its own text and cite its sentence IDs exactly as given. Never invent source IDs or links.
Keep numbers, names and claims faithful to their sources. Write in clear, plain English. Follow the TASK at the end of the input."""
NO_WEB_RULE = "\nUse only the paper as evidence. If it does not cover something, say so."

VARIANT_TEXT = {
    "simpler": "Explain it again, more simply: shorter sentences, everyday words, one analogy.",
    "example": "Give one concrete example that makes this click.",
    "technical": "Explain it again more technically and precisely.",
    "rerun": "Explain it again with the new length/depth settings.",
}


def build_prompt(ctx: TaskContext, db: Session, thread: Thread, messages: list[Message], ctl: dict, kind: str) -> list[dict]:
    anchor = Anchor.model_validate(thread.anchor) if thread.anchor else None
    parts = [paper_text(ctx.paper, ctx.source), ctx.reader_text()]
    if earlier := earlier_conversations(db, thread.reading_id, thread.id):
        parts.append(earlier)
    parts.append(local_context(ctx.source, anchor))
    task_lines = []
    prior, last = messages[:-1], messages[-1]
    if hist := history_text(prior):
        task_lines.append(hist)
    if kind == "explain" and len(messages) == 1 and anchor and anchor.kind == "figure":
        task_lines.append("TASK: Explain this figure/table: what it shows, how to read it, and what it tells us about the paper's claims.")
    elif kind == "explain" and len(messages) == 1 and anchor and anchor.kind == "term" and anchor.term:
        task_lines.append(f"TASK: Explain the term “{anchor.term}”: what it means, how this paper uses it, and an example if it helps.")
    elif kind == "explain" and len(messages) == 1:
        task_lines.append("TASK: Explain what the selected text means and why it matters for the reader's goal.")
    else:
        task_lines.append(f"TASK: Reply to the reader's latest message: {last.content}")
    task_lines.append(controls_text(ctl))
    task_lines.append(ANSWER_RULES.format(web=WEB_RULE if ctl["external"] else NO_WEB_RULE))
    parts.append("\n\n".join(task_lines))
    content = [{"type": "input_text", "text": p} for p in parts]
    # Keep the paper/reader prefix cacheable by putting images before the TASK block.
    content[-1:-1] = figure_images(ctx, anchor)
    return content


def _image_part(image: bytes, detail: str = "high") -> dict:
    return {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(image).decode(),
            "detail": detail}


def figure_images(ctx: TaskContext, anchor: Anchor | None) -> list[dict]:
    """Attach the original figure and, when requested, its selected region at source resolution."""
    if not anchor or anchor.kind != "figure" or not anchor.figure_id:
        return []
    fig = next((f for f in ctx.source.figures if f.id == anchor.figure_id), None)
    path = storage.figures_dir(ctx.paper.id) / fig.image if fig and fig.image else None
    region = anchor.figure_region
    if path is None or not path.is_file():
        if region is not None:
            raise FigureRegionUnavailable("The figure image is unavailable. Try asking about the caption instead.")
        return []
    if region is None:
        return [_image_part(path.read_bytes())]
    try:
        original = path.read_bytes()
        with Image.open(BytesIO(original)) as image, BytesIO() as crop:
            width, height = image.size
            image.crop((floor(region.left * width), floor(region.top * height),
                        ceil(region.right * width), ceil(region.bottom * height))).save(crop, format="PNG")
            selected = crop.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise FigureRegionUnavailable("The selected region could not be cropped from this figure.") from error
    return [
        {"type": "input_text", "text": "Full figure for context:"},
        _image_part(original, detail="low"),
        {"type": "input_text", "text": "Selected region to answer about:"},
        _image_part(selected),
    ]


def clean_citations(text: str, known: set[str]) -> tuple[str, list[str]]:
    """Drop citation ids that aren't real sentences; return cleaned text and cited ids in order."""
    cited: list[str] = []

    def fix(m: re.Match) -> str:
        ids = [x for x in _SID.findall(m.group(1)) if x in known]
        for x in ids:
            if x not in cited:
                cited.append(x)
        return f"[{', '.join(ids)}]" if ids else ""

    return _CITE.sub(fix, text), cited


# ---------------------------------------------------------------- streaming replies

def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def stream_reply(thread_id: int, ctl: dict, kind: str, user_id: int) -> Iterator[str]:
    """Generate the assistant reply to the last message in a thread, as SSE events.
    meta → status* → delta* → done | error. The reply is saved even if the client disconnects."""
    with SessionLocal() as db:
        thread = db.get(Thread, thread_id)
        reading = db.get(Reading, thread.reading_id)
        ctx = load_ctx(db, reading, user_id)
        messages = list(db.scalars(select(Message).where(Message.thread_id == thread_id).order_by(Message.id)))
        reply = Message(thread_id=thread_id, role="assistant", content="", status="streaming", controls=ctl)
        db.add(reply)
        db.commit()
        reply_id = reply.id
    known = {s.id for s in ctx.source.sentences}
    yield sse("meta", {"thread_id": thread_id, "message_id": reply_id})

    text, status, err = "", "aborted", None
    web_citations = {"web": [], "web_status": None}
    try:
        with SessionLocal() as db:
            prompt = build_prompt(ctx, db, thread, messages, ctl, kind)
        tools = None
        if ctl["external"]:
            query = next(
                (msg.content for msg in reversed(messages) if msg.role == "user" and msg.content not in VARIANT_TEXT.values()),
                thread.title or ctx.paper.title or "",
            )
            query = " ".join(query.removeprefix("Explain: ").split()).strip("“”")
            if len(query.split()) < 5:
                query = f"{query} {ctx.paper.title or ''}".strip()
            tools = [{"type": "web_search", "query": query[:128]}]
        for ev, payload in llm.stream(
            "explain" if kind == "explain" else "ask", system=WEB_SYSTEM if ctl["external"] else SYSTEM, user=prompt,
            tools=tools,
            images=sum(1 for p in prompt if p.get("type") == "input_image"),
            ctx=llm.CallContext(trigger="user_action", user_id=user_id, paper_id=ctx.paper.id, reading_id=ctx.reading_id, thread_id=thread_id, message_id=reply_id),
        ):
            if ev == "delta":
                text += payload
                yield sse("delta", {"text": payload})
            elif ev == "status":
                yield sse("status", {"text": payload})
            elif ev == "done":
                text = payload.text or text
                if ctl["external"]:
                    data = payload.data or {}
                    links = data.get("web") or []
                    web_citations = {
                        "web": links,
                        "web_status": "failed" if data.get("web_failed") else ("cited" if links else "empty"),
                    }
                    if links and not data.get("web_failed") and data.get("web_results_only"):
                        web_citations["web_status"] = "results"
        status = "done"
    except llm.LLMUnavailable as e:
        status, err = "error", f"AI unavailable: {e}"
    except FigureRegionUnavailable as e:
        status, err = "error", str(e)
    except ProviderError as e:
        log.warning("stream_reply provider error: %s", e)
        status, err = "error", e.user_message
    except Exception as e:  # noqa: BLE001
        log.exception("stream_reply failed")
        status, err = "error", f"Something went wrong while answering ({type(e).__name__}). Try again."
    finally:
        cleaned, cited = clean_citations(text, known)
        citations = {"paper": cited, **web_citations}
        with SessionLocal() as db:
            m = db.get(Message, reply_id)
            m.content, m.status = (cleaned if status != "error" else (cleaned or err or "")), status
            m.citations = citations
            thread = db.get(Thread, thread_id)
            thread.updated_at = utcnow()
            db.commit()
        if status == "done":
            _bg.submit(summarize_thread, thread_id, user_id)
    if status == "done":
        yield sse("done", {"message_id": reply_id, "content": cleaned, "citations": citations})
    else:
        yield sse("error", {"message_id": reply_id, "detail": err})


# ---------------------------------------------------------------- background: thread summaries

def summarize_thread(thread_id: int, user_id: int) -> None:
    try:
        with SessionLocal() as db:
            thread = db.get(Thread, thread_id)
            msgs = list(db.scalars(select(Message).where(Message.thread_id == thread_id, Message.status == "done").order_by(Message.id)))
            convo = "\n".join(f"{m.role}: {m.content[:1200]}" for m in msgs[-10:])
            res = llm.generate(
                "thread_summarize",
                system="Summarize a reader's conversation about a paper in at most 40 words: what they asked and the key answer. No preamble.",
                user=f"Topic: {thread.title}\n\n{convo}",
                ctx=llm.CallContext(trigger="background", user_id=user_id, reading_id=thread.reading_id, thread_id=thread_id),
            )
            thread.summary = res.text.strip()[:600]
            db.commit()
    except llm.LLMUnavailable:
        pass
    except Exception:  # noqa: BLE001
        log.exception("summarize_thread failed")


# ---------------------------------------------------------------- structured tasks

class _Def(BaseModel):
    definition: str
    src: list[str]


class _Refine(BaseModel):
    refined: str
    changes: list[str]
    corrections: list[RefineCorrection]


class _Q(BaseModel):
    question: str
    options: list[str]
    answer_index: int
    explanation: str
    src: list[str]


class _Qs(BaseModel):
    questions: list[_Q]


LEVEL_FOR_DEF = {
    "new": "someone new to the field: plain words, no jargon",
    "some": "someone with some background",
    "expert": "an expert: precise and brief",
}


register(TaskSpec("define_short", _Def, lambda ctx, p: f"""Rewrite the short popup definition of the term “{p['term']}” (as used in this paper) for {LEVEL_FOR_DEF[p['level']]}.
The reader found the current one unhelpful{(' (' + p['reason'] + ')') if p.get('reason') else ''}: “{p['current']}”
definition: ONE sentence, at most 25 words. src: sentence ids where the paper uses or defines it.""", schema_name="definition"))

register(TaskSpec("note_refine", _Refine, lambda ctx, p: f"""Improve the reader's note below. Keep their voice and roughly the same length (±20%); fix unclear wording and grammar.
If the note says something the paper contradicts, fix it in "refined" and add an entry to corrections (claim = what was wrong, src = sentence ids showing the paper's version).
changes: up to 4 short bullet descriptions of what you changed.

{p['context']}
NOTE: {p['body']}""", schema_name="refined_note"))

register(TaskSpec("quiz_from_notes", _Qs, lambda ctx, p: f"""Write {p['n']} multiple-choice review questions that test what these notes are about (using the paper as the source of truth).
Each: 3 options with exactly one correct, answer_index, a one-sentence explanation, src = 1–3 supporting sentence IDs that directly justify the correct answer. src must never be empty. Avoid trick questions.

NOTES:
{p['notes']}""", schema_name="questions"))


def define_short(ctx: TaskContext, term: str, level: str, current: str, reason: str | None) -> _Def:
    """Popup definition at another level (after 👎 too technical / too basic). The full explanation is
    a normal Explain conversation about the term ("Explain more")."""
    return run_task("define_short", ctx, {"term": term, "level": level, "current": current, "reason": reason})  # type: ignore[return-value]


def refine_note(ctx: TaskContext, note: Note) -> _Refine:
    anchor = Anchor.model_validate(note.anchor) if note.anchor else None
    return run_task("note_refine", ctx, {"body": note.body, "context": local_context(ctx.source, anchor)})  # type: ignore[return-value]


def questions_from_notes(db: Session, ctx: TaskContext, notes: list[Note]) -> int:
    texts = []
    for n in notes:
        quote = (n.anchor or {}).get("quote", "")
        texts.append(f"- [{n.label}] {n.body or ''}" + (f" (about: “{quote[:200]}”)" if quote else ""))
    out: _Qs = run_task("quiz_from_notes", ctx, {"notes": "\n".join(texts), "n": min(5, max(2, len(notes) + 1))})  # type: ignore[assignment]
    known = {s.id for s in ctx.source.sentences}
    created = 0
    for q in out.questions:
        if not (2 <= len(q.options) <= 5 and 0 <= q.answer_index < len(q.options)):
            continue
        sources = [x for x in q.src if x in known]
        if not sources:
            continue
        order = list(range(len(q.options)))
        random.Random(q.question).shuffle(order)  # models tend to put the answer first
        options = [q.options[i] for i in order]
        db.add(QuizItem(reading_id=ctx.reading_id, origin="notes", kind="mcq", question=q.question, options=options,
                        answer=q.options[q.answer_index], explanation=q.explanation, sources=sources))
        created += 1
    db.commit()
    return created


def notes_markdown(paper_title: str, notes: list[Note], source: SourceDoc | None) -> str:
    labels = {"general": "General", "key_idea": "Key idea", "question": "Question", "method": "Method", "from_ai": "From AI"}
    secs = {s.id: s for s in source.sections} if source else {}
    pars = {p.id: p for p in source.paragraphs} if source else {}
    sents = {s.id: s for s in source.sentences} if source else {}
    lines = [f"# Notes — {paper_title}", ""]
    for n in notes:
        a = n.anchor or {}
        where = ""
        sid = (a.get("sentence_ids") or [None])[0]
        if sid and sid in sents:
            sec = secs.get(pars[sents[sid].paragraph_id].section_id)
            where = f" · §{sec.number} {sec.title}" if sec and sec.number else (f" · {sec.title}" if sec else "")
        lines.append(f"## {labels.get(n.label, n.label)}{where}")
        if a.get("quote"):
            lines.append(f"> {a['quote']}")
            lines.append("")
        if n.body:
            lines.append(n.body)
        lines.append("")
    return "\n".join(lines)
