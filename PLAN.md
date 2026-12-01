# Papermaxxing — Implementation Plan

Status: draft v1 · 2026-11-30
Inputs: Figma prototype (12 screens: Library, Preferences ×2, Add paper, Reader: Explain / Explain multi-select / Ask / Note / Definition / Figure-crop Ask / Paper settings, Review) + user-study / showcase update plan.

---

## 0. TL;DR — the decisions that shape everything

1. **Stack**: React + TypeScript + Vite on the front end. Python **FastAPI** on the back end. SQLite (SQLAlchemy) locally, swappable for Postgres. Files for PDFs, figure images and memory. LLM answers stream to the browser over SSE.
   - **No PDF viewer.** The PDF is only parsed on the backend. The reader shows **reading blocks only**: LLM-generated blocks, or, in "Original" mode, the parsed original text rendered as the same kind of blocks.
   - **Models are configurable per task** (§6.2.1). One config file maps each task (blocks, explain, define, …) to a model. **OpenAI (GPT) is the default provider**, behind a provider interface, so others (e.g. Anthropic) can be added as adapters.
2. **Everything anchors to the original paper.** On ingest, every sentence in the PDF gets a stable ID (`S0412`) with its section, paragraph and page number. Generated reading blocks, notes, highlights, definitions, chat messages, quiz items and citations all point at **source sentence IDs**, never at generated text. Regenerating the adapted paper (new preferences) therefore never breaks notes or links.
3. **Three objects, three memories**:
   - `Paper`: canonical and shared across users. Holds the parsed source, figures, a global digest and cached definitions. Memory: `paper_digest.md`.
   - `User`: preferences (versioned) plus a knowledge model. Memory: `users/{uid}/memory.md`.
   - `Reading` = User × Paper: per-paper settings, plan, render versions, notes, threads and progress. Memory: `users/{uid}/readings/{pid}/memory.md`.
4. **One generic LLM pipeline.** Every AI feature is a declarative `TaskSpec` that says which context layers it needs, its prompt template and its output schema. The model it uses comes from the model config, not from code. All features run through the same `run_task()`: build context → call LLM → validate citations → persist → emit memory events. Explain, Ask, Define, Figure-QA, Refine-note, Quiz-gen and the rest are config, not bespoke code.
5. **Preference changes**:
   - **User defaults** changed → apply to new readings and to *future AI interactions* only. Existing rendered papers are not touched; they just show an optional "re-render with new defaults" banner.
   - **Paper settings** changed → new plan + new render version. Blocks regenerate lazily, current section first. The old version is kept so the user can revert.
6. **Before reading**: show the abstract + TLDR first (pulled from Semantic Scholar, with an LLM fallback). Settings are prefilled from defaults. A **live preview** shows the abstract rendered with the chosen settings. A **goal-fit check** warns when the paper may not answer the user's goal.

---

## 1. What the Figma shows → what we build (baseline + changes)

| Screen (Figma) | Keep | Change from update plan |
|---|---|---|
| Library | List of papers, progress, Continue/Review/Start, search | Progress shows its label (`Goal 2/4` vs `Paper 60%`), can be hidden. Add "Conversations" count. ("You might like" recommendations: removed; see §12.1.) |
| Preferences | About you, known topics (New/Some/Expert), goals, reading style, **presentation (Original / AI-expanded / AI-summarized)**, when AI helps, answer length, explain-with (Plain words / Examples / Other…), after-reading. (Language dropdown: removed; English only, see §12.2.) | **Collapsible sections**, each with a "What this changes" line and a **live preview**. **Detailed topic picker** (hierarchical, searchable). **Theme: Light / Dark / System.** "What Papermaxxing remembers about you" (memory viewer). |
| Add paper | Upload / arXiv / DOI, per-paper goal, familiarity + **✦ Ask Me**, time, "anything to find out", AI settings with "use my preferences", reading plan panel, "Good to know first" | Show the **TLDR together with the abstract** first; repeat the TLDR at the top of the plan panel. **Custom goal** option. **Goal-fit warning**. **Editable plan** (read/skim/skip/optional, reorder, time). **Preview** of the paper in the chosen presentation. |
| Reader | 3 columns: Sections/Figures/Progress · paper · AI panel (Explain/Ask/Notes, AI on/off). Selection toolbar (Highlight / Note / Explain / Ask). Dashed hard words → Definition popover (👍/👎, Ask AI, Save to notes). Figure crop → Ask with the image. Expand icon on AI answer. Paper settings modal. | **Length + depth controls inside** Explain/Ask. **Citations**: paper (`§3.2 ¶1 ↗`) **and external** (`[1] ↗`). **Conversation history** (thread list, resume). Notes: **Refine with AI**, **Make review questions**. Definition feedback label: "Was this explanation helpful *to you*?". **"Show original" expands the source sentences inline** (no PDF viewer). Progress bar: choose measure, label it, hide it. |
| Review | Paper picker, Sum up, Quiz, My notes, Concepts, Export, Remind | **Split Sum Up and Quiz** into separate tabs/collapsibles, each with a one-line purpose. **Scope picker**: whole paper / a section / a concept / my reading goal. Smaller activities (3 questions per round). Questions generated from notes show here. |

---

## 2. Tech stack

**Frontend**
- React 19 + TypeScript + Vite, React Router.
- TanStack Query for server state; Zustand for UI state (selection, panel tab, theme).
- Tailwind CSS with **CSS variables for theme tokens** (`--bg`, `--fg`, `--muted`, `--line`, `--accent`, `--hl-select`, `--hl-note`). `data-theme="dark|light"` on `<html>`. The wireframe's black/white style maps cleanly onto this.
- Radix UI primitives (Popover, Dialog, Tabs, Collapsible, Toggle group) for accessible popovers and modals.
- No PDF library on the front end: the reader renders blocks from the API only.
- `react-markdown` + `remark-math` + `rehype-katex` for AI text with math.
- `react-image-crop` for figure cropping.
- SSE client: `@microsoft/fetch-event-source` (supports POST bodies).
- Testing: Vitest + Testing Library; Playwright for end-to-end.

**Backend (Python 3.12)**
- FastAPI + Uvicorn, Pydantic v2, SQLAlchemy 2 + Alembic, SQLite with FTS5 for search.
- PDF:
  - **Docling** (or `marker-pdf`) for layout, reading order, sections, figures/tables and captions.
  - **PyMuPDF** (`fitz`) to render pages internally (backend only) so figure/table images can be cropped out, plus a plain-text fallback.
  - `pysbd` for sentence splitting (handles "et al.", "Fig. 2", "Eq. 3").
  - Optional: arXiv LaTeX source when available, for better equations.
- Metadata: arXiv API, Crossref (DOI), **Semantic Scholar Graph API**. Semantic Scholar provides `abstract`, `tldr`, references and recommendations.
- LLM: a small provider interface with an **`openai` SDK implementation first** (Responses API). Other providers such as Anthropic can be added later as adapters. **Which model runs which task lives in `config/models.yaml`** (§6.2.1). Three aliases, filled with the team's chosen GPT models:
  - `fast`: a small, cheap GPT model for definitions, term extraction, thread summaries, memory updates.
  - `main`: a strong general GPT model for blocks, explain, ask, plan.
  - `deep`: the strongest GPT model, optional for hard figure questions.
  - Uses OpenAI **structured outputs** (JSON schema) for blocks/plans/quizzes, **image input** for figure questions, the built-in **`web_search` tool** for external citations, and OpenAI's **automatic prompt caching** (we keep the paper text as a stable prefix at the start of every prompt so it gets cache hits).
- Embeddings (optional at first): local `sentence-transformers` for alignment checks and cross-paper concept search.
- Background jobs: an in-process asyncio worker with a `jobs` table, so there are no extra services locally. Swap to `arq` + Redis if needed.
- Testing: pytest, plus a small prompt-eval harness (see §10).

**Repo layout**
```
papermaxxing/
  frontend/            # Vite app
  backend/
    app/
      api/             # FastAPI routers (thin)
      core/            # config, db, auth, sse, errors
      models/          # SQLAlchemy tables
      schemas/         # Pydantic I/O + LLM output schemas
      services/
        ingest/        # fetch, parse, segment, figures, digest
        llm/           # client, tasks registry, prompts/, citations
        context/       # ContextBuilder + layers
        memory/        # MemoryStore, MemoryUpdater, events
        generation/    # plan, goal-fit, blocks, terms, alignment
        interactions/  # explain/ask/define/figure/notes/quiz/summary (mostly TaskSpecs)
        review/        # scheduling, scoring
        progress/
      workers/         # job runner
    data/              # gitignored: papers/, users/
    tests/
  prototype/           # existing wireframes
```

---

## 3. Architecture overview

```
 React (Library · Preferences · Add · Reader · Review)
    │  REST (JSON)          │  SSE (LLM token stream, job progress)
    ▼                       ▼
 FastAPI routers ──► services ──────────────────────────────┐
    │                  │                                    │
    │          ┌───────┴──────────┐                         │
    │          │ run_task(spec,…) │◄── TaskSpec registry    │
    │          └───┬──────┬───────┘   (explain, ask, define,│
    │              │      │            plan, blocks, …)     │
    │     ContextBuilder  LLM client (OpenAI, cache, tools) │
    │      │   │    │                                       │
    │  Paper  User  Reading memory/state                    │
    │      ▼   ▼    ▼                                       │
 SQLite (+FTS5)   data/ files (PDF, figures, *.md)          │
    ▲                                                       │
 Job worker: ingest → digest → (on start) plan → blocks ◄───┘
 MemoryUpdater: consumes events → rewrites memory.md files
```

---

## 4. Core concepts and data model

### 4.1 Source document (per Paper, shared)
Built once at ingest:
```jsonc
SourceDoc {
  paper_id, page_count,
  sections: [{ id: "sec-3.2", number: "3.2", title: "Attention", level: 2,
               paragraph_ids: [...], page_start }],
  paragraphs: [{ id: "P0087", section_id, sentence_ids: [...], kind: "text|caption|equation|list" }],
  sentences:  [{ id: "S0412", paragraph_id, text, page }],
  figures:    [{ id: "fig-2", label: "Figure 2", kind: "figure|table", page,
                 image_path, width, height, caption_sentence_ids, referenced_by_sentence_ids,
                 table_markdown? }],
  equations:  [{ id: "eq-1", latex?, page, sentence_id? }],
  references: [{ id: "ref-12", raw, doi?, s2_id? }]
}
```
- Sentence IDs are **global, sequential and immutable**. They are the universal anchor.
- `page` is kept only for labels like "p. 4". The reader never shows PDF pages.
- `referenced_by_sentence_ids` is found by regex (`Fig(ure)?\.?\s*2`, `Table 3`). It powers the "figure ↔ text" links.

### 4.2 Anchor (shared shape used by every interaction)
```jsonc
Anchor {
  kind: "sentences" | "span" | "term" | "figure_region" | "section" | "paper" | "note",
  sentence_ids?: ["S0412","S0413"],
  char_range?: { sentence_id, start, end },   // partial selection
  block_id?: "B-…",                           // if selected in adapted view
  render_version_id?,
  quote: "We call our particular attention…",  // display + LLM context
  figure?: { figure_id, rect?: [x0,y0,x1,y1] },  // crop within the figure image, normalized 0–1
  section_id?, note_id?
}
```
If a selection happens in an AI-written block, the frontend sends `block_id` + the generated sentence IDs, and the backend maps them to their `source` sentence IDs. If it happens in an `original` block (parsed original text), the DOM spans carry `data-sid` directly.

### 4.3 Preferences: two layers

**User defaults** (`user_prefs`, versioned; each save creates a new row):

| Group | Field | Affects rendering? | Affects interactions? |
|---|---|---|---|
| About you | role, field, known_topics[{topic_id, level}] | ✓ | ✓ |
| Goals | learn_topics[], default_goal, reading_style | ✓ (plan) | ✓ |
| Presentation | presentation: original / expanded / summarized, mark_hard_words | ✓ | – |
| AI help | ai_mode: on_request / mark_words / never | ✓ (term marks) | ✓ |
| AI answers | answer_length, explain_with[] (+ custom "Other"), technical_depth, cite_external | – | ✓ |
| After reading | quiz, reminders | – | review |
| Display | theme, font_size, show_progress, progress_measure | – | – |

**Reading settings** (per Reading): goal (preset or custom text), familiarity, time_budget, find_out (optional question), `use_my_preferences: bool` plus overrides for any render-affecting field. The effective settings are always `resolve(user_prefs@version, reading.overrides)`. The resolved snapshot is stored on each render version so we know exactly what produced it.

### 4.4 Tables (SQLAlchemy)
```
users(id, username UNIQUE, password_hash, display_name?, onboarded bool, created_at, last_login_at)
user_prefs(id, user_id, version, data JSON, created_at)            -- append-only
topics(id, parent_id, name, aliases JSON)                           -- taxonomy for picker
user_concepts(user_id, concept_key, familiarity 0..1, evidence JSON, updated_at)

papers(id, title, authors JSON, year, venue, doi, arxiv_id, s2_id,
       abstract, tldr, tldr_source, pdf_path, status, created_at)
paper_sources(paper_id, source JSON, parser_version)
paper_terms(paper_id, term_key, surface_forms JSON, first_sentence_id, difficulty)
definitions(id, paper_id, term_key, level, language, text, sources JSON, model, created_at) -- shared cache

readings(id, user_id, paper_id, settings JSON, prefs_version_id, status,
         current_render_version_id, current_plan_id, last_position JSON, created_at)
plans(id, reading_id, version, items JSON, prereqs JSON, goal_fit JSON, edited_by_user bool)
render_versions(id, reading_id, settings_snapshot JSON, status, created_at)
blocks(id, render_version_id, section_id, ord, type, content JSON, status)

highlights(id, reading_id, anchor JSON, color, created_at)
notes(id, reading_id, anchor JSON, label, body, origin: user|ai|definition|thread,
      refined_from_id?, created_at, updated_at)
threads(id, reading_id NULL, user_id, title, anchor JSON, kind: explain|ask|figure|note,
        summary, created_at, updated_at)
messages(id, thread_id, role, content, citations JSON, controls JSON, model, tokens JSON, created_at)
feedback(id, user_id, target_type, target_id, value: helpful|not_helpful, reason?, created_at)

goal_items(id, reading_id, text, linked_section_ids JSON, linked_concepts JSON, done bool)
section_progress(reading_id, section_id, state: unread|seen|read, dwell_ms, updated_at)

quiz_items(id, reading_id, scope JSON, kind: mcq|short|recall, question, options JSON,
           answer, explanation, sources JSON, origin: auto|notes, ease, interval, due_at)
quiz_attempts(id, quiz_item_id, response, correct, created_at)
summaries(id, reading_id, scope JSON, user_text, ai_points JSON, missed JSON, created_at)
reminders(id, reading_id, due_at, done)

events(id, user_id, reading_id?, type, payload JSON, created_at, processed bool)
jobs(id, kind, target_id, status, progress, error, created_at, updated_at)
```
FTS5 virtual tables cover `papers(title, abstract)`, `notes(body, quote)` and `messages(content)` for library search.

### 4.5 File layout
```
data/
  papers/{paper_id}/
    original.pdf              # kept for re-parsing; never sent to the reader
    source.json
    figures/{fig_id}.png
    thumb.png                 # page-1 thumbnail for the Library
    digest.md                 # paper-level memory (shared)
  users/{user_id}/
    memory.md                 # user memory
    readings/{paper_id}/memory.md   # reading memory
    crops/{uuid}.png          # figure crops sent to LLM
```

---

## 5. Frontend — pages and interactions

### 5.0 Sign up / Log in (`/signup`, `/login`) — demo-grade
- One centred card in the same wireframe style, with a theme toggle in the corner.
  - **Sign up**: username + password + confirm password → "Create account". Inline errors: "Username taken", "Passwords don't match".
  - **Log in**: username + password → "Log in". Links switch between the two pages.
- No email, no password reset, no verification.
- **Flow**:
  - **New account** → `/welcome`, a short onboarding wizard (§5.2). It uses the same preference sections one step at a time (About you → Goals → Presentation, with the live preview → How AI helps), with **Skip for now** on every step. Then → empty Library with "Add your first paper".
  - **Returning user** → Library, or the page they were trying to open.
- **Route guard**: every page except `/login` and `/signup` checks `GET /api/me`. A 401 redirects to `/login?next=…`.
- The nav gets a small user menu ("alex ▾" → My preferences · Log out).

### 5.1 App shell
- Top nav (Library · Review · My preferences · user menu) with a theme toggle (☀/☾/auto) in the nav.
- Theme: read `localStorage` first to avoid a flash, then sync with `user_prefs.display.theme`. `system` follows `prefers-color-scheme`. Every color comes from CSS variables. Figure images get a subtle light card background in dark mode so diagrams stay readable. Highlight colors have dark-mode variants.
- Global toast, SSE job-progress indicator, keyboard shortcuts (`h` highlight, `n` note, `e` explain, `a` ask, `Esc` close).

### 5.2 Onboarding → Preferences (`/preferences`; first run: `/welcome` wizard right after sign up, one section per step with Skip, then `POST /me/onboarded`)
Layout: collapsible cards **About you · Your goals · How the paper is presented · How AI helps · After reading · Display · What we remember**. Each card header shows a one-line summary when collapsed (e.g. "Master's · CS · 3 topics").

Interactions:
- **"What this changes"** caption under every setting (e.g. "Answer length: how long Explain/Ask replies are by default; you can still change it per answer").
- **Topic picker**: searchable combobox over the `topics` taxonomy, e.g. Machine learning → NLP → Transformers. Free text is allowed. Each topic gets a New/Some/Expert segmented control. Suggested subtopics appear when a parent is added.
- **Live preview panel** (sticky on the right while the "presented" / "AI helps" cards are open). It shows **one fixed sample paragraph** from a well-known paper, rendered with the current choices:
  - Presentation original/expanded/summarized → the paragraph changes.
  - Mark hard words → dashed underlines appear.
  - Familiarity on that topic → the expanded text adds or drops background.
  - Answer length / explain-with → a sample "Explain" reply below.
  - Implementation: a script precomputes the combinatorial grid for the sample (presentation 3 × familiarity 3 × length 3 × explain-with 3 ≈ 81 variants, about $1 once). It ships as static JSON (English), so the preview is instant. A custom "Other…" style calls `POST /api/preview/render` live, with a spinner.
- "Explain with → Other…" opens a text field ("e.g. analogies to cooking"). It is stored as `explain_with_custom`.
- **What we remember**: shows `memory.md` rendered and editable. The user can delete lines and add facts, and there is a "Forget everything" button. Edits are written back through `PUT /api/me/memory`.
- Save → creates a new prefs version. A toast says "Applies to new papers and future AI answers. Already-open papers keep their current version — you can re-render them from Paper settings."

### 5.3 Library (`/`)
- Paper rows: thumbnail (page-1 render), title, goal, "Stopped at §3", notes count, threads count, progress (labelled measure, or hidden), action button (Start / Continue / Review).
- Search box: FTS over papers, notes and conversations, with grouped results that link to `reader?anchor=…`.
- Row menu: Remove, Duplicate reading with different settings (later), Export notes.
- Empty state: a big "Add your first paper" call to action.

### 5.4 Add paper (`/add`, a 4-step page on one screen like the Figma)
**Step 1 – Paper**: drop a PDF, or paste an arXiv/DOI/URL.
- `POST /api/papers` returns `paper_id` immediately.
- The **metadata card** (title, authors, year, pages) appears within about 1 s from Semantic Scholar / arXiv / Crossref.
- Parsing runs as a background job with a progress bar (`GET /api/jobs/{id}/stream`).
- If the paper already exists (same DOI / arXiv / hash), it reuses the shared parse instantly.

**Step 1.5 – "What is this paper?"** (new): one card showing the **TLDR and the abstract together**. The TLDR is a bold one-liner on top, with a badge "from Semantic Scholar" or "AI-generated". The full abstract sits directly below it, expanded by default; long abstracts get a "Show less" toggle. The card appears before the settings so the user can decide what they want. It stays visible while they fill in Step 2.

**Step 2 – For this paper**:
- Goal chips (Main idea / How it works / Ideas for my work / Worth reading?) plus **"Custom…"** free text. Prefilled from defaults, with a "Reset to my defaults" link.
- Familiarity New/Some/Expert plus **✦ Ask Me**: a mini-dialog of 2–3 quick questions about this paper's prerequisite concepts (from `prereqs`). Answers → `POST /readings/{id}/familiarity-check` → a suggested level with a reason ("You knew softmax but not encoder–decoder → Some"). It also updates `user_concepts`.
- Time 15 / 30 / 60+ min.
- "Anything you want to find out?" (optional).
- **AI settings for this paper**: "Use my preferences" checkbox. Unchecking it expands inline overrides: presentation, hard words, length, explain-with.

**Right panel – Your reading plan** (live; recomputed with a 600 ms debounce when the inputs change, `POST /readings/{id}/plan:preview`):
- The TLDR is repeated as a one-line header above the plan rows, so the user sees what the paper is about while editing the plan.
- **Goal-fit banner** when the fit is low: "⚠ This paper may not fully address *'how it compares to RNN speed'* — §6 touches on training cost only." Buttons: keep, or edit goal.
- Plan rows: ★ read / ○ optional / – skip / ◐ skim, plus estimated minutes and a one-line "why".
  - **Editable**: click the icon to cycle state, drag to reorder, ✕ to remove. A total time is shown against the budget.
  - "Regenerate plan" and "Reset" buttons. An edited plan gets `edited_by_user = true` and is not overwritten by later recomputes unless the user confirms.
- "Good to know first" concept chips. Click one → definition popover (same component as the reader).
- **Preview tab**: "How this paper will read" shows the **abstract rendered** in the chosen presentation, side by side with the original. This demonstrates the effect of the settings on *this* paper.
- **Progress measure** choice: "Track: my goal / the whole paper / don't show".

**Start reading →**
- Creates the render version and kicks off block generation, prioritized by plan order (first ★ section first).
- Navigates to the reader. The first section usually streams in within seconds.

### 5.5 Reader (`/read/:readingId`)
Layout (as in Figma): **left** Sections · Figures · Progress · Tip; **centre** paper; **right** AI help panel (On/Off · Explain / Ask / Notes) plus a 4th tab **History** (or a thread dropdown inside Ask).

**Top bar**: title · settings summary ("Goal: Main idea · Some · 30 min") · presentation quick-switch `Original | Expanded | Summarized` (a shortcut for the paper setting; switching to Original is instant because it needs no LLM) · ⚙ Paper settings · Done → Review.

**Centre: rendering**
- `BlockRenderer` maps `block.type` to a component:
  - `heading`, `paragraph`, `summary` (with a "summarized from ¶1–¶4" chip), `key_point`, `expanded_paragraph` (original sentence plus an inline expansion styled as an aside), `figure`, `table`, `equation` (KaTeX), `skip_note` ("§1 Introduction — skipped in your plan · [show summary] [show original]"), `pending` (skeleton while generating).
- Each generated sentence is a `<span data-gid data-src="S0412,S0413">`. The **source link UX** (no PDF viewer; the original text comes from `source.json`):
  - Hover a generated sentence → its source sentences are shown in a small tooltip, labelled "§3.2 ¶1 · p. 4".
  - Click the `↗` chip, or "Show original" in the toolbar → the source sentences **expand inline** under the block in a quoted, monospace-free "Original" style. A block-level "Show original paragraph" toggle shows the whole source paragraph(s).
  - Citation chips in AI answers (`§3.2 ¶1 ↗`) scroll to the block that covers those sentences and flash it. If that section was skipped or summarized, they expand the original sentences inline at that spot.
- **Original mode**: the parsed original text rendered as `original` blocks with the same span structure (selectable, themeable, hard-word marks still work). No LLM call is needed.
  - **✦ Expand on demand**: hovering a paragraph shows a small "✦ Expand" button in the margin (also in the selection toolbar). Clicking it streams an `expansion` aside under that paragraph (background, intuition, example per the user's explain-with), styled exactly like the asides in AI-expanded mode, with `src` links. The aside can be collapsed or removed, and is saved so it is still there next time. Hidden when AI help is Off.
- Hard words (if enabled): dashed underline on `paper_terms` surface forms, limited to those above the user's familiarity threshold. The first occurrence per section is marked, not every one.
- Figures render the extracted image with caption. "Mentioned in: §3.2 ¶3" links to `referenced_by` sentences. Sentences that reference a figure get a `↔ Fig 2` chip.

**Selection toolbar** (Figma: Highlight / Note / Explain / Ask)
- Selection snaps to whole sentences by default. Holding Alt allows a precise span. Multi-sentence selection is supported (light blue in Figma).
- Positioned with Floating UI above the selection.
- If the selection is 1–4 words and matches a term, a **Define** button is added.

**Explain tab**
- Shows "You selected: …", then the streaming answer with citation chips: paper chips `§3.2 ¶1 ↗` (click → flash source) and external chips `[1] Vaswani blog ↗` (open in a new tab; a hover card shows title + domain).
- **Inline controls** (new) above the answer:
  - Length `Short · Medium · Long`.
  - Depth `Intuitive · Standard · Technical`.
  - Style `Plain · Example · Math · {custom}`.
  - Changing a control re-runs the answer (same thread, new message, marked as a variant). Defaults come from preferences, and a hint says so.
- Quick actions: **Simpler**, **Give an example**, **More technical**, **+ Save to notes**, **Ask a follow-up**. A follow-up turns the explain into a thread and switches to Ask.
- 👍/👎 "Helpful to you?" on every answer.

**Ask tab** (conversation)
- "Asking about:" shows an anchor chip (quote / Fig crop / section / whole paper). It is changeable and can be cleared.
- Message list with citations and the expand icon (⤢ opens a wide modal for long answers).
- Same length/depth controls in a compact row above the input.
- **Conversation continuity**:
  - The thread dropdown at the top lists "New conversation" plus recent threads for this paper (title, anchor, last message time).
  - A **History tab** shows all threads for this paper, searchable, with "Continue".
  - Threads stay attached to their anchor: opening a thread scrolls and highlights its passage.
  - Global "Conversations" lives in Library search.
  - A new thread can say "Bring in context from earlier conversations". This is on by default: the backend includes relevant summaries from previous threads (§6.4).

**Notes tab**
- Filter All / Key idea / Question / Method / From AI. Each note card shows label, quote, body, "Go to text", "Ask AI", and **⋯ → Refine with AI**, **Make review questions**, Edit, Delete.
- **Refine with AI** shows a diff of original vs refined (clearer, fixes errors against the paper, keeps the user's voice) → Accept / Edit / Discard. The original is kept as `refined_from_id`.
- **Make review questions** (from one note, or "from all notes" at the bottom) → creates `quiz_items(origin=notes)` and shows a toast "3 questions added to Review".
- Export Markdown (with quotes and § links).

**Note popover** (Figma "New note · §3.2.1"): quote, text, label chips, Ask AI / Cancel / Save. New: a ✦ button inside the text area for "Help me phrase this".

**Definition popover** (Figma)
- Term, short in-context definition (from cache if available), then "In this paper:" one line with a `§` chip.
- Actions: **Ask AI** (opens Ask with a term anchor), **Save to notes**.
- Feedback row with explicit wording: "Was this explanation helpful to you? 👍 👎". 👎 asks one optional reason (Too technical / Too basic / Wrong / Not what I meant). This updates the user concept model and regenerates at another level if asked.

**Figures and image questions**
- Hovering a figure shows a toolbar: **Ask about figure**, **Explain figure**, **Crop**, **Open large**.
- Crop mode: a dashed rectangle (Figma) drawn over the figure image. On release, the selection toolbar appears (Highlight region / Note / Explain / Ask).
- The front end sends `{figure_id, rect}` in normalized coordinates. The **server crops** the stored high-resolution figure image (no client upload needed). The Ask panel shows the cropped thumbnail as the anchor (Figma: "Asking about: Fig 2" + image).
- Tables: if the parser extracted the table as Markdown, render it as an HTML table (selectable like text). Otherwise show the table image, which supports crop + ask like figures.
- Region notes/highlights are stored with a `figure_region` anchor and drawn as outline boxes.

**Left rail**
- Sections with plan markers (★ ○ – ◐) and ✓ when read. The current section is bold (scroll-spy).
- Figures list. Progress bar with an explicit label ("Goal: 2 of 4 done" or "Paper: 60% read"). The ⋯ menu offers switch measure / hide.
- Goal checklist (collapsible): goal items auto-tick, and the user can tick manually.

**Paper settings modal** (Figma)
- Same fields as Add paper step 2, plus overrides, plus "Re-render with my new defaults" if the defaults have changed since this render.
- Save → if any render-affecting field changed, a confirm dialog: "This re-generates the reading view and plan. Notes, highlights and conversations are kept." → new render version. The reader swaps blocks section by section while showing "Updating…" skeletons. A "Previous version" link is available for the session.
- If only interaction fields changed (e.g. answer length), save instantly with no re-render.

**AI Off**: the AI panel collapses to Notes only, hard-word marks hide, and the toolbar shows Highlight / Note only.

**Reading position**: periodically `PATCH /readings/{id}/position` with `{section_id, sentence_id, render_version_id}`. Reopening restores scroll to that sentence.

### 5.6 Review (`/review?reading=…`)
- Header: paper picker (Figma dropdown, with status), "Open reader ↗".
- **Scope bar** (new): `Whole paper · Section ▾ · Concept ▾ · My goal`. It filters every activity below.
- **Tabs / collapsibles** (new), each with a purpose line:
  1. **Sum up**: "Recall the big picture in your own words; AI shows what you missed." Text box → **Compare with AI** → key points with § chips, plus "You covered ✓ / You missed ✗" per point.
  2. **Quiz**: "Check specific concepts. 3 questions per round." MCQ / short answer. Feedback shows the correct answer, a short why and `Source §3.5 ↗` (deep-links to the reader). Short answers are graded by the LLM with a rubric. "Another 3", "Only questions from my notes".
  3. **My notes**: as in Figma, plus Refine / Make questions.
  4. **Concepts**: concept chips with familiarity dots. Click → definition plus "Also in: RT-2" (cross-paper via `user_concepts` / `paper_terms`).
- Footer: Export notes · Remind me in N days (spaced repetition picks N from quiz performance).
- Global `/review` with no paper selected shows a **"Due today"** queue across papers.

### 5.7 Frontend state and plumbing
- `api/` – typed client generated from FastAPI OpenAPI (`openapi-typescript`).
- `useStreamTask(kind, payload)` – one hook for every streaming AI call. It returns `{text, citations, status, abort}`.
- `useAnchorFromSelection()` – turns a DOM selection into an `Anchor` using `data-sid` / `data-gid` / `data-src`.
- `SourceLinkContext` – a registry of mounted sentence spans, so any component can call `flashSource(["S0412"])`.
- Components: `BlockRenderer`, `SentenceSpan`, `CitationChip`, `SelectionToolbar`, `DefinitionPopover`, `NotePopover`, `ExplainPanel`, `ThreadView`, `ThreadList`, `ControlsRow` (length/depth/style), `FigureCrop`, `PlanEditor`, `GoalFitBanner`, `PrefSection` (collapsible + "what this changes"), `PreviewPane`, `ProgressBar` (labelled/hideable), `ThemeToggle`.

---

## 6. Backend — functions and services

### 6.0 Accounts and sessions (`core/auth.py`) — demo-grade
Kept deliberately simple; this is for demos and the user study, not production.
- **Sign up**:
  - Validate the username (3–32 chars, letters/digits/`_`; unique, case-insensitive) and the password (at least 4 chars, nothing more).
  - Hash with `bcrypt` (one line via `passlib`, so we never store plain text even in a demo).
  - Create the `users` row, a default `user_prefs` v1, and an empty `data/users/{id}/memory.md`.
  - Log the user in.
- **Log in**: check the hash → put `user_id` in a **signed session cookie** (Starlette `SessionMiddleware`, secret from `.env`, httpOnly, SameSite=Lax, 30-day expiry). No JWT, no refresh tokens.
- **Log out**: clear the cookie.
- **`current_user` dependency**: every protected router takes `user = Depends(current_user)`. It reads `user_id` from the session or raises 401. Every query is filtered by `user.id`, so users only see their own readings, notes and threads. Papers stay shared.
- **Dev conveniences**: a seed script creates `demo / demo` with a sample paper, and the `DEV_AUTO_LOGIN=demo` env flag skips the login page while developing.
- **Not included** (on purpose): email, password reset, rate limiting, CSRF tokens, OAuth. Since everything goes through `current_user`, these can be added later without touching features.

### 6.1 Ingestion pipeline (`services/ingest`)
Job `ingest_paper(paper_id)`:
1. `fetch_source(input)` → PDF bytes plus identifiers. Handles arXiv (`/pdf/…`, plus the e-print LaTeX if available), DOI (via Crossref/Unpaywall for an open-access PDF) and uploads. Dedupes on sha256 / doi / arxiv_id.
2. `fetch_metadata(ids)` → Semantic Scholar (`title, authors, year, venue, abstract, tldr, references, s2_id`), falling back to arXiv / Crossref. This is **fast-path**: done before parsing, so the TLDR card shows immediately.
3. `parse_layout(pdf)` → Docling document (sections, paragraphs, figures, tables, captions, reading order). Drop headers, footers and page numbers.
4. `segment_sentences(paragraphs)` → `pysbd`. Assign global sentence IDs and keep the page number.
5. `extract_figures(doc)` → crop each figure/table region from a 2× PyMuPDF page render into `figures/*.png` (backend-only render, discarded afterwards). Tables also get Markdown when the parser can extract them. Link captions. Regex `referenced_by`. Save a page-1 thumbnail.
6. `extract_terms(source)` → **fast** LLM, per section: candidate technical terms + surface forms + difficulty (1–5) + first sentence ID. Merge, dedupe, normalize `term_key`. Stored in `paper_terms`.
7. `build_digest(source)` → **main** LLM, map-reduce over sections. Output: per-section 2–3-sentence summary, key contributions, method outline, main results, limitations, glossary (term → one-liner), prereq concepts, estimated reading minutes per section (words ÷ wpm). Written to `digest.md` + JSON. If no TLDR came from Semantic Scholar, `tldr = digest.tldr` with `tldr_source = "ai"`.
8. Mark `papers.status = ready`, and publish job progress after each step.

All of this is per paper and shared: a second user adding the same paper skips steps 1–7.

### 6.2 Generic LLM layer (`services/llm`)
```python
class TaskSpec(BaseModel):
    name: str                         # "explain", "ask", "define", "plan", "blocks", ...
    # no model here: resolved from config/models.yaml by task name (see 6.2.1)
    needs: set[Literal["vision","tools","structured","web_search"]] = set()
    template: str                     # prompts/{name}.j2
    context_layers: list[LayerSpec]   # which layers + token budgets (see 6.3)
    output: type[BaseModel] | None    # structured output schema (None = free text w/ citations)
    stream: bool
    tools: list[str] = []             # e.g. ["web_search"] when cite_external
    max_tokens: int
    persist: Literal["thread","note","quiz","block","none"]
    emits: list[str]                  # event types for memory

async def run_task(spec_name, *, user_id, reading_id=None, anchor=None,
                   params: dict = {}, thread_id=None) -> TaskResult | AsyncIterator[StreamEvent]:
    spec   = REGISTRY[spec_name]
    ctx    = await ContextBuilder(user_id, reading_id).build(spec, anchor, params, thread_id)
    msgs   = render_prompt(spec, ctx, params)          # cache-friendly ordering
    model  = models.resolve(spec.name, override=params.get("model"))  # see 6.2.1
    raw    = await llm.call(model, spec, msgs)         # retries, fallback, streaming, tool loop, usage log
    result = parse_output(spec, raw)                   # pydantic validate / repair once
    result = citations.resolve(result, ctx)            # [S0412] -> §3.2 ¶1 chip; [W1] -> url
    await persist(spec, result, ...)
    await events.emit(spec.emits, ...)
    return result
```
Shared helpers:
- `llm.call()`
  - Dispatches to the provider adapter of the resolved model (OpenAI first).
  - Keeps the stable prefix (system rules + paper text + digest) byte-identical and first, so OpenAI's automatic prompt caching applies. (An Anthropic adapter would add `cache_control` markers instead.)
  - Streams deltas as SSE events `{type: "delta"|"citation"|"done"|"error"}`.
  - Runs the tool loop for `web_search`.
  - Records every call with `usage.record(...)` (§6.2.2). This is built into `llm.call` itself, so no feature can forget it.
- `structured(spec, schema)` → the tool-use / JSON-schema output mode, plus one repair retry on validation error.
- `citations.resolve()`:
  - The model is told to cite paper evidence as `[S0412]` (or `[S0412-S0415]`) and external sources as `[W1]`.
  - The resolver checks the IDs exist and are in the provided context (drops or flags hallucinated IDs).
  - It converts each ID to a `{label: "§3.2 ¶1", sentence_ids, section_id, page}` chip.
  - External: `{n, title, url, snippet}` from the web-search results.
- `prompts/` – Jinja templates, one per task, plus `_system.j2` (persona, citation rules, "never invent sentence IDs", English output).
- `sse.stream_task(...)` – the FastAPI `StreamingResponse` adapter used by all streaming endpoints.

#### 6.2.1 Model configuration (different models for different tasks)
Code never names a model. Each task is looked up by name in `backend/config/models.yaml`:
```yaml
providers:
  openai:    { api_key_env: OPENAI_API_KEY }
  # anthropic: { api_key_env: ANTHROPIC_API_KEY }   # optional adapter, add later

aliases:                      # short names you can reuse below
  fast: openai/<small GPT model>      # fill in the exact model IDs the team picks
  main: openai/<main GPT model>
  deep: openai/<strongest GPT model>

defaults: { model: main, temperature: 0.3, max_tokens: 1024, fallback: fast }

tasks:                        # any field omitted -> defaults
  extract_terms:      { model: fast, max_tokens: 2000 }
  build_digest:       { model: main, max_tokens: 4000 }
  compute_plan:       { model: main, temperature: 0.2 }
  generate_blocks:    { model: main, max_tokens: 8000, temperature: 0.2 }
  validate_src:       { model: fast }
  render_preview:     { model: main }
  explain:            { model: main, max_tokens: 1200 }
  ask:                { model: main, max_tokens: 1500 }
  define_short:       { model: fast, max_tokens: 200 }
  define_more:        { model: main }
  figure_ask:         { model: deep, fallback: main }   # must be vision-capable
  expand_paragraph:   { model: main, max_tokens: 600 }
  note_refine:        { model: main }
  quiz_generate:      { model: main }
  grade_short_answer: { model: fast }
  summary_compare:    { model: main }
  familiarity_probe:  { model: fast }
  thread_summarize:   { model: fast, max_tokens: 150 }
  memory_update:      { model: fast, max_tokens: 1200 }
```
- **Resolution order**: per-request override (dev mode only) > env var `PM_MODEL__<TASK>` (e.g. `PM_MODEL__EXPLAIN=fast`) > runtime override saved from the dev page > `tasks.<name>` > `defaults`. Aliases are expanded last, so switching every "main" task to a new model is a one-line change.
- **Provider interface** (`services/llm/providers/`):
  ```python
  class LLMProvider(Protocol):
      capabilities: set[str]          # vision, tools, structured, web_search, prompt_cache, streaming
      async def generate(self, model: str, messages, *, system, schema=None, tools=None,
                         images=None, max_tokens, temperature, stream: bool, cache_prefix: bool)
  ```
  The OpenAI adapter is implemented first. Features a provider lacks degrade gracefully: no `web_search` → fall back to a Semantic Scholar search tool; no prompt cache → just send the prefix; no native structured output → JSON mode + validation.
- **Startup validation**: every task's model must exist and must have the capabilities in `TaskSpec.needs` (e.g. `figure_ask` needs `vision`). A misconfigured task fails loudly at boot, not mid-study.
- **Fallback**: on repeated 429/5xx/timeout, retry once on `fallback`. The message records which model actually answered.
- **Observability**: every call is recorded with task, model, tokens, latency and cost (§6.2.2). The dev page shows totals per task, which makes it easy to see where a cheaper model is good enough.
- **Dev page `/dev/models`** (hidden behind a dev flag): a table of tasks with the current model, a dropdown to change it live (saved as a runtime override in the DB), and a "Try it" button that runs the task on a sample input with two models side by side.
- **Study option**: an optional `experiments` block can assign a model per participant group (e.g. `explain: {A: main, B: fast}`), recorded on every message for later analysis.
- **Rendering strategy** lives in the same file: `render: { strategy: lazy, prefetch_sections: 1 }`. `lazy` (default) renders the current ★ section plus the next one, then others when the reader scrolls near them. `eager` renders everything when the user clicks Start.

#### 6.2.2 Cost and usage recording
Every LLM call goes through `llm.call()`, which calls `usage.record()` after the response (or the error). Nothing else needs to remember to log.

**Table `llm_calls`** (append-only):
```
llm_calls(
  id, created_at,
  user_id?, reading_id?, paper_id?, thread_id?, message_id?,   -- who/what it was for (null for shared work like ingest)
  task,                       -- "generate_blocks", "explain", ...
  trigger,                    -- "user_action" | "background" | "prefetch" | "ingest" | "dev_try"
  provider, model, model_alias, was_fallback bool, experiment_group?,
  input_tokens, output_tokens, cached_input_tokens, reasoning_tokens?, cache_write_tokens?,   -- '?' = provider-specific
  images int, web_searches int,
  latency_ms, time_to_first_token_ms,
  cost_usd,                   -- computed at record time from the price table
  price_version,              -- which price table was used
  status,                     -- "ok" | "error" | "retried" | "aborted" (user closed the panel)
  error?
)
```
- **Prices** live in `config/pricing.yaml`: per model, $/M input, cached input and output tokens (plus cache-write for providers that charge it), plus per web search call. `cost_usd` is computed when the call is recorded and stamped with `price_version`, so old rows stay correct when prices change. A script can recompute all rows under a new table if needed.
- **Streaming**: usage comes from the final stream event. If the user aborts, the partial usage is still recorded with `status = aborted`.
- **Attribution**: `trigger` separates what users directly caused (Explain click) from background work (memory updates, prefetching sections nobody reads). That is the key number for "is lazy rendering worth it".
- **Shared work**: ingest calls (terms, digest) have `paper_id` but no `user_id`, so the per-paper cost is counted once even if many users read it.
- **Export for analysis**:
  - `GET /dev/usage/export.csv?from=&to=` (dev flag) and `python -m app.scripts.export_usage --out usage.parquet`.
  - Suggested analyses: cost per participant per session, cost per task, cost per paper (ingest + renders), cache hit rate, fallback rate, wasted prefetch (rendered blocks never viewed, joined with `section_progress`).
- **Optional guardrail** (off by default): `budget: { per_user_daily_usd: 2.0 }` in config. When exceeded, background tasks pause and the UI shows "AI paused for today". Useful during an unattended study.

### 6.3 Context manager (`services/context`)
`ContextBuilder(user_id, reading_id).build(spec, anchor, params, thread_id)` assembles **layers** in a fixed, cache-friendly order. Each layer has a token budget and a priority, and lower-priority layers truncate first.

| # | Layer | Source | Stable? (cache) |
|---|---|---|---|
| 1 | System rules | `_system.j2` | ✓ |
| 2 | **Paper source** – full sentence-tagged text (`[S0412] …`), or for long papers digest + retrieved sections | `source.json` / `digest.md` | ✓ per paper |
| 3 | Paper digest + glossary | `digest.md` | ✓ per paper |
| 4 | User profile – resolved prefs compiled to instructions ("Explain for a Master's CS student; New to robotics; short answers; use plain words") | `user_prefs` + reading overrides | ✓ per session |
| 5 | User memory (trimmed to budget) | `memory.md` | mostly |
| 6 | Reading memory – goal, plan, position, open questions, concepts covered | reading `memory.md` + DB | mostly |
| 7 | Related past threads – summaries of the top-k threads in this reading (by anchor overlap + keyword/embedding sim) | `threads.summary` | – |
| 8 | Local anchor context – selected sentences ± 2 neighbours, section heading, linked figure caption, referencing sentences; for figures, the **crop image** + full figure image (small) | `source.json` | – |
| 9 | Thread history – last N turns verbatim + rolling summary of older turns | `messages`, `threads.summary` | – |
| 10 | Task params – controls (length/depth/style), user question | request | – |

- Papers are ~8–25k tokens, so layer 2 is the **whole paper** in a cached prefix for most papers. This is simpler and more accurate than retrieval. For longer papers (>60k tokens), switch to digest + retrieved sections (BM25 over sentences + section of anchor).
- `tokens.count()` uses the API's token counting, with a cheap estimate when offline.
- Interaction controls in layer 10 override layer 4 (an explicit request beats defaults).
- `ContextBuilder` is the **only** place that reads memory and prefs for prompts, so every feature gets consistent personalization.

### 6.4 Memory system (`services/memory`)
**Files** (Markdown, human-readable, user-editable, size-capped):

`users/{uid}/memory.md` (≤ ~800 tokens)
```md
## Profile
- Master's student in CS; interested in vision-language models and robot learning.
## Knowledge
- Comfortable: softmax, dot product, CNNs.
- Struggles with: positional encodings (asked 3×), reading statistical tables.
## Style
- Prefers examples over math; said "too long" on 2 answers → keep short.
## Open interests
- Wants to compare Transformers vs RNN speed.
```
`users/{uid}/readings/{pid}/memory.md` (≤ ~600 tokens)
```md
## Goal: Main idea (custom: "how is this faster than RNNs?")
## Progress: read Abstract, §3.1–3.2; stopped at §3.2.2.
## Understood: Q/K/V lookup analogy.
## Open questions: why divide by √dk (thread #12, answered); multi-head benefit (unanswered).
## Conversations: #12 √dk scaling — answered with variance argument. #15 Fig 2 dot product.
```
`papers/{pid}/digest.md`: shared, built at ingest, never contains user data.

**Write path**
- Every interaction emits an `Event` (`explain_requested`, `definition_feedback`, `quiz_answered`, `note_created`, `thread_message`, `section_read`, `answer_control_changed`, `pref_changed`, …).
- `MemoryUpdater` runs (a) at the end of a reading session (tab hidden / 10 min idle), (b) every N=20 events, or (c) on demand. It sends `current memory.md + new events (compact)` to a **fast** LLM with the instruction "update the memory; keep ≤ budget; keep stable facts; remove contradicted ones; never record sensitive personal info", then writes the file. The previous version is stored for undo.
- **Feedback is NOT fed into memory yet** (decided 2026-12-01): 👍/👎 on answers and definitions is only stored in the `feedback` table. How to use it without bloating prompts is an open design question — see §12.4.
- **Deterministic updates** bypass the LLM:
  - `user_concepts` familiarity (+ for helpful defs at a lower level / correct quiz; − for 👎 "too technical", repeated questions).
  - `section_progress`.
  - Thread summaries (updated after each assistant turn by a fast-model "summarize this thread in ≤ 60 words" call).
- **Read path**: only via `ContextBuilder` layers 5–7.
- **Precedence**: explicit preferences > interaction controls > memory. Memory never silently overrides a setting; it only adds nuance.
- **Transparency**: the "What we remember" page is editable, and a reader-panel ⓘ shows which memory lines were used for an answer (`messages.controls.memory_used`).

### 6.5 Generation (`services/generation`)

**`compute_plan(reading_id, settings) → Plan`** (main model, structured)
- Input: TLDR + abstract, digest (section summaries + minutes), goal (+ custom text), familiarity, time budget, find_out, reading style.
- Output:
```jsonc
{ "items": [{ "section_id": "sec-3", "action": "read|skim|optional|skip",
              "minutes": 15, "why": "Core of the method" }],
  "prereqs": [{ "concept": "encoder–decoder", "why": "…" }],
  "goal_items": ["Understand what replaces recurrence", "Know the headline result"],
  "goal_fit": { "score": 0.0-1.0, "addressed": [...], "not_addressed": [...],
                "message": "This paper may not fully address …", "evidence": ["S0331"] } }
```
- Validation: section IDs exist and minutes sum is near the budget (a deterministic rebalance if over).
- `plan:preview` runs this without persisting. `PUT /plan` saves user edits (`edited_by_user`).

**`generate_blocks(render_version_id, section_id)`** (main model, structured, one call per section, parallel with limited concurrency, ordered by plan priority)
- Input layers: system, paper source (cached), digest, user profile, reading memory, the plan item for this section (read/skim/skip), **section source sentences tagged with IDs**, figure list for the section, and terms above the user's threshold.
- Instructions by presentation mode:
  - **original**: no rewriting. Return `original` blocks that reference paragraph IDs (no LLM call needed). Optionally add `term` marks.
  - **expanded**: keep every original sentence. After hard sentences, add `expansion` asides (background, intuition, example per explain_with). Expansions cite the sentences they explain.
  - **summarized**: rewrite the section into fewer sentences at the right level. **Every output sentence must list its source sentence IDs.**
  - The plan action modulates this: `skip` → a one-paragraph `skip_note` summary only, `skim` → key points only, `read` → full mode.
- Output schema:
```jsonc
{ "section_id": "sec-3.2",
  "blocks": [
    { "type": "heading", "text": "3.2 Attention" },
    { "type": "summary|paragraph|key_point|expansion|original",
      "sentences": [ { "text": "Attention works like a soft lookup table.",
                       "src": ["S0412","S0413"] } ],
      "paragraph_ids": ["P0087"] },               // for type=original
    { "type": "figure", "figure_id": "fig-2", "lead_in": "…", "src": ["S0420"] },
    { "type": "equation", "equation_id": "eq-1", "gloss": "…", "src": ["S0416"] }
  ],
  "terms": [ { "term_key": "multi-head-attention", "surface": "multi-head attention",
               "short_def": "Several attention operations run in parallel…",
               "src": ["S0418"] } ] }
```
- **Source alignment / validation** (`align.validate_blocks`):
  1. Every `src` ID must exist and be within the section. Otherwise drop it and mark the sentence `src_uncertain`.
  2. Cheap faithfulness check: embedding similarity between the generated sentence and the concatenated sources. If below threshold, flag it, or re-ask with "fix src mappings only" for that block (fast model).
  3. Sentences with no `src` (pure expansions) are rendered with a different style ("AI added context") and cite their target sentence.
- This answers "how to link the summarized paper to the original": **mapping happens at generation time** (the LLM emits `src` per sentence, which costs almost nothing since it already sees the tagged IDs), then **cheap post-hoc verification**.
- **Definitions with blocks**: `terms[].short_def` from block generation seeds the `definitions` cache at the reading's level. The popover then opens instantly, and the long/in-context version is generated only on "More" or 👎.
- Streaming to the client: each section's blocks are saved as they finish, and `GET /render/{id}/stream` pushes `section_ready` events. The reader replaces skeletons.

**`render_preview(paper_id, settings, target="abstract")`**: same prompt as blocks, on the abstract only, not persisted (cached by settings hash). Used by the Add-paper Preview tab and the Preferences live preview for custom options.

### 6.6 Interactions (all `TaskSpec`s through `run_task`)

| Task | Default model (configurable) | Anchor | Context layers | Output | Persist |
|---|---|---|---|---|---|
| `explain` | main | sentences/span/term/figure_region | 1–6, 8, 10 (+7 light) | text + `[S…]`/`[W…]` cites | new thread(kind=explain) + message |
| `explain_variant` (Simpler / Example / More technical / control change) | main | same thread | + 9 | text | message in same thread |
| `ask` | main | any or none (whole paper) | 1–10 | text + cites | thread/message; thread summary update |
| `define_short` | fast | term | 2(section only), 3, 4, 8 | `{definition, in_paper, src}` | `definitions` cache (paper, term, level, lang) |
| `define_more` | main | term | + 5 | longer def + example + cites | cache |
| `figure_explain` / `figure_ask` | main (deep optional) | figure_region | 1–6, 8 (crop + full figure + caption + referencing sentences), 9, 10 | text + cites | thread(kind=figure) |
| `expand_paragraph` (Original mode "✦ Expand") | main | paragraph (sentences) | 1–6, 8 | `{sentences[{text, src}]}` = an `expansion` block | `blocks` row attached to the current render version (shown on reload; removable) |
| `note_assist` (help me phrase) | fast | note anchor | 4, 8 | text suggestion | – |
| `note_refine` | main | note | 4, 8, note body | `{refined, changes[], corrections[{claim, src}]}` | new note version |
| `quiz_from_notes` | main | notes[] | 2/3, 4, notes | `[{question, kind, options, answer, explanation, src}]` | `quiz_items(origin=notes)` |
| `quiz_generate` | main | scope (paper/section/concept/goal) | 2, 3, 4, 6 | same | `quiz_items(origin=auto)` |
| `grade_short_answer` | fast | quiz item | item + sources | `{correct, score, feedback}` | attempt |
| `summary_compare` | main | scope | 2/3, 4, user text | `{key_points[{text, src}], covered[], missed[], feedback}` | `summaries` |
| `familiarity_probe` (Ask Me) | fast | prereqs | 3, 4 | 2–3 questions; then `{suggested_level, reason, concept_updates}` | `user_concepts` |
| `goal_fit` | main | paper | 3, goal | part of `compute_plan` (also callable alone when a custom goal is typed) | plan |
| `thread_summarize` | fast | thread | 9 | ≤60 words | `threads.summary` |
| `memory_update` | fast | – | memory.md + events | new memory.md | file |

External citations: when `cite_external` is on (default on for `ask` and `explain`, controllable per answer), attach OpenAI's built-in `web_search` tool, restricted to scholarly / reputable domains where possible. The prompt requires: "prefer paper evidence; use web only for background not in the paper; cite every external claim as [W#]". Results map to external chips. Semantic Scholar can also resolve the paper's own references (`ref-12`) into links when an answer cites them.

Definition feedback (`POST /feedback`, target = definition):
- Records helpful / not_helpful plus a reason.
- Updates `user_concepts`.
- With reason "too technical/basic", calls `define_short` at an adjusted level and offers it.
- Aggregate negative feedback across users invalidates the shared cache entry.

### 6.7 Preference change semantics

| Change | Immediate effect | Rendered papers | Plans | Memory |
|---|---|---|---|---|
| User default, interaction field (length, explain-with, depth, cite_external) | New prefs version; next AI call uses it (unless the reading overrides it) | untouched | untouched | event `pref_changed` |
| User default, render field (presentation, hard words, familiarity) | New version; **new readings** use it | untouched. Each reading's banner: "Your defaults changed — re-render?" (only if the reading uses defaults for that field) | untouched | event |
| User default, display (theme, progress) | instant, client-side + saved | – | – | – |
| Reading setting: goal / familiarity / time / find_out | Recompute plan (preview first, confirm) | new render version if presentation-relevant (familiarity, goal) | new plan version (user edits: ask "keep my edits / replace") | reading memory updated |
| Reading setting: presentation / hard words override | — | **new render version**; lazy regeneration (current section → visible → rest); old version kept 1 session for revert | unchanged | event |
| Reading setting: interaction override | next AI call | – | – | – |

Implementation:
- `resolve_settings(user_id, reading_id) → EffectiveSettings` (pure function; used everywhere).
- `settings_diff(old, new) → {render: bool, plan: bool, interaction: bool}` drives what to regenerate.
- `render_versions.settings_snapshot` makes each rendered view reproducible.
- Notes, highlights and threads are anchored to source sentence IDs, so they render on any version. If an anchor came from a `block_id` of an old version, it is re-projected via its stored `sentence_ids`.

### 6.8 Progress (`services/progress`)
- The client reports viewport visibility per section (IntersectionObserver + dwell time). Calls are batched to `POST /readings/{id}/progress` every 15 s.
- `section_state`: `seen` after 5 s visible, `read` after dwell ≥ 40% of the estimated minutes or manual ✓.
- **Full-paper progress** = words in read sections ÷ total words.
- **Goal progress** = done `goal_items` ÷ total. A goal item auto-completes when its linked sections are read *and*, if quiz is on, a related quiz item was answered. It can also be ticked manually.
- The label is always shown with the bar ("Goal 2/4" / "Paper 60%"). The preference `show_progress` hides it everywhere (Library + Reader).

### 6.9 Review and scheduling (`services/review`)
- Quiz pool per reading. Generated lazily per scope when the Review tab opens (3 at a time), plus notes-derived items.
- SM-2-lite per item (`ease`, `interval`, `due_at`). "Remind me in N days" uses the earliest due item, or the user's choice.
- `GET /review/due` → items due across readings.
- Reminders: local app → an in-app badge + optional browser notification. Email later.

### 6.10 Jobs and streaming
- `jobs` table + asyncio worker (`workers/runner.py`). Kinds: `ingest`, `digest`, `render_section`, `memory_update`, `thread_summary`, `quiz_generate`.
- Priorities: interactive > render (visible section) > render (rest) > background (memory).
- `GET /api/jobs/{id}/stream` (SSE) for progress. `GET /api/renders/{id}/stream` for section-ready events.
- LLM answer streaming: `POST /api/tasks/{name}/stream` (SSE) as one generic endpoint, or thin per-feature routes calling the same function.
- Concurrency limit and retry with backoff on 429/5xx. Every call is logged with tokens and cost.

### 6.11 API surface (REST, `/api`)
```
Auth / user
  POST   /auth/signup  {username, password}  -> sets session cookie, returns user
  POST   /auth/login   {username, password}  -> sets session cookie
  POST   /auth/logout                         GET /me  (401 if not logged in)
  POST   /me/onboarded
  GET    /me/prefs                            PUT /me/prefs           -> new version
  GET    /me/prefs/versions
  GET    /me/memory                           PUT /me/memory          DELETE /me/memory
  GET    /topics?q=                           (taxonomy search)

Preview
  GET    /preview/sample                      (static grid)
  POST   /preview/render     {settings}       (custom options; sample paragraph)

Papers (shared)
  POST   /papers             {file | url | doi | arxiv}   -> {paper_id, job_id}
  GET    /papers/{id}                         (meta, abstract, tldr, status)
  GET    /papers/{id}/source                  (sections/paragraphs/sentences/figures)
  GET    /papers/{id}/figures/{fig}.png       GET /papers/{id}/thumb.png
  GET    /jobs/{id}   ·  GET /jobs/{id}/stream

Readings
  POST   /readings           {paper_id, settings}          GET /readings (library)
  GET    /readings/{id}                       PATCH /readings/{id}/settings  -> {diff, actions}
  POST   /readings/{id}/plan:preview          GET/PUT /readings/{id}/plan
  POST   /readings/{id}/familiarity-check     (Ask Me: GET questions / POST answers)
  POST   /readings/{id}/render                -> render_version_id (start/re-render)
  GET    /renders/{rv}/blocks?section=        GET /renders/{rv}/stream
  POST   /renders/{rv}/revert
  PATCH  /readings/{id}/position              POST /readings/{id}/progress
  GET    /readings/{id}/progress

Annotations
  GET/POST /readings/{id}/highlights          DELETE /highlights/{id}
  GET/POST /readings/{id}/notes               PATCH/DELETE /notes/{id}
  POST   /notes/{id}/refine                   POST /notes/{id}/accept-refine
  POST   /readings/{id}/notes/questions       {note_ids | all}
  GET    /readings/{id}/notes/export.md

AI interactions (SSE where marked ⚡)
  ⚡POST /readings/{id}/explain     {anchor, controls}
  ⚡POST /threads/{tid}/messages    {content, controls}          (ask + follow-ups + variants)
  POST   /readings/{id}/threads     {anchor, kind, title?}       GET /readings/{id}/threads?q=
  GET    /threads/{tid}                                          DELETE /threads/{tid}
  GET    /readings/{id}/definitions/{term_key}?level=            (cache-first; fast)
  ⚡POST /readings/{id}/definitions/{term_key}/more
  POST   /readings/{id}/crops       {figure_id, rect} -> {crop_id, url}
  ⚡POST /readings/{id}/figure-ask  {crop_id|figure_id, question, controls}
  POST   /feedback                  {target_type, target_id, value, reason?}

Review
  GET    /readings/{id}/review?scope=          (summary + quiz + notes + concepts bundle)
  ⚡POST /readings/{id}/summary/compare {scope, text}
  POST   /readings/{id}/quiz/generate {scope, n}
  POST   /quiz/{item}/answer           {response}
  GET    /review/due                   POST /readings/{id}/reminders

Search
  GET    /search?q=                    (papers, notes, conversations)

Dev (dev flag only)
  GET    /dev/models                   (tasks, resolved model, usage stats)
  PUT    /dev/models/{task}            {model, temperature?, max_tokens?}
  POST   /dev/models/{task}/try        {models: [...], sample_input}
  GET    /dev/usage?group_by=task|model|user|paper&from=&to=   (cost summary)
  GET    /dev/usage/export.csv?from=&to=                       (raw llm_calls rows)
```

---

## 7. Prompt sketches (abridged)

**System (shared)**
> You are Papermaxxing, a reading companion for academic papers. The paper is given with sentence IDs like [S0412]. Ground claims in the paper and cite them as [S####] (ranges allowed). Never invent IDs. If you use outside knowledge from web search, cite it as [W#]. If the paper does not answer something, say so. Write in English. Reader profile: {compiled_profile}. Follow the per-request controls over the profile.

**Explain** (user turn)
> Selected passage ({section_label}): «{quote}» [S0412–S0413]
> Nearby text: {neighbours}
> Controls: length={short|medium|long} (≈{40|120|250} words), depth={intuitive|standard|technical}, style={plain|example|math|custom:"…"}.
> Explain what this passage means and why it matters for the reader's goal ({goal}). Cite paper sentences.

**Blocks**: see the schema in §6.5. Mode-specific rules are as listed there. Plus: "every `sentences[].src` must be IDs from SECTION SOURCE below; expansions explain, never contradict; keep numbers verbatim; keep figure/equation references."

**Note refine**
> Improve clarity of the user's note while keeping their voice and length (±20%). If the note contradicts the paper, add a correction citing [S####]. Return {refined, changes, corrections}.

**Goal fit**
> Given the digest and the reader's goal "{goal}", list which parts of the goal the paper addresses (with evidence IDs) and which it does not. Score 0–1. If < 0.6, write a one-sentence warning a student would understand.

---

## 8. Milestones (each ends with something demoable)

| # | Milestone | Contents |
|---|---|---|
| M0 | Skeleton (2–3 days) | Monorepo, FastAPI + SQLite + Alembic, Vite app, routing, theme tokens + **dark/light/system toggle**, typed API client, **sign up / log in / log out** + route guard, empty onboarding wizard shell, seed demo user |
| M1 | Ingest + Original-mode reader | Upload/arXiv/DOI, metadata + TLDR fast path, Docling parse, sentence IDs, figure/table extraction, reader showing `original` blocks (no LLM yet), Library list. Model config file + provider interface + OpenAI adapter. |
| M2 | Preferences + Add paper | Collapsible prefs with explanations, topic taxonomy picker, prefs versioning, static preview grid; Add page with TLDR/abstract, defaults prefill, custom goal, plan + goal-fit, editable plan, Ask Me, abstract preview |
| M3 | Adapted rendering | `run_task` core, ContextBuilder v1, block generation for all 3 presentations, src alignment + validation, streaming sections, source-link UX (hover tooltip, inline "Show original", citation flash), hard-word marks, `/dev/models` page, paper settings + re-render/versioning |
| M4 | Core interactions | Selection toolbar, highlights, notes (popover + tab + export), Explain with inline controls + variants, Ask threads + **history/continuity**, definitions (cache + popover + clarified feedback), paper + external citations |
| M5 | Figures (partly deferred) | Done: whole-figure Explain / Ask / Note with the image sent to the model. Deferred: crop tool and region anchors (§12.6) |
| M6 | Memory + progress (done) | Compact one-line events → batched fast-model updates into capped lists (reader: knows / struggles / interests / style; reading: understood / open questions / struggles); progress line computed by code; memory injected as one compact line; editable in Preferences and Paper settings. Progress from time on screen + ✓ ticks + goal checklist, labelled and hideable. Not built: a separate per-concept familiarity table (the memory lists cover it for now). Feedback → memory out of scope (§12.4). |
| M7 | Review (done) | Scope picker, Sum up / Quiz split with purposes, quiz generation (MCQ) + grading, notes → questions, spaced repetition (SM-2-lite) + due counts, reminders (in-app). Not built: short-answer grading, browser notifications. |
| M8 | Polish | Search (FTS), keyboard shortcuts, empty/error states, usage export script, accessibility pass, dark-mode audit of every screen. (Future features: §12.) |

Suggested order for a team of 3–4: one person on ingest/generation (M1→M3 backend), one on reader frontend (M1→M5), one on prefs/add/review (M2, M7), with shared ownership of `run_task`/ContextBuilder in M3.

---

## 9. Non-functional notes
- **Cost**: paper source is cached per paper (prompt caching), definitions are cached across users, and the preview grid is static. Rendering a 15-page paper ≈ 10–20 section calls. Interactions are small deltas on a cached prefix.
- **Latency targets**: TLDR card < 2 s; first section visible < 15 s after Start; definition popover < 300 ms (cache) / < 2 s (miss); explain first token < 1.5 s.
- **Privacy**: local-first; memory files are user-visible/editable; no user data in paper-level files; the app never sends the user's identity to external APIs.
- **Robustness**: parse failures fall back to a PyMuPDF plain-text extraction, split by page, with sentence IDs (no sections). Original mode always works because it needs no LLM.
- **Config**: `.env` holds `OPENAI_API_KEY`, `S2_API_KEY` (optional) and `PM_MODEL__*` overrides. `config/models.yaml` holds the task → model map and budgets.

## 10. Testing and evaluation
- Unit: sentence segmentation and figure extraction on 5 fixture PDFs; settings resolution/diff; citation resolver; model config resolution + startup validation; SM-2 scheduling.
- API: pytest + httpx against a test DB with a **fake LLM** (recorded fixtures) so CI is deterministic.
- Prompt evals (`backend/evals/`, run manually): 5–10 papers × 3 profiles. Automatic metrics:
  - % of generated sentences with valid `src`.
  - Faithfulness (LLM-judge on sentence vs sources).
  - Plan budget adherence.
  - Goal-fit sanity on deliberately mismatched goals.
  - Definition level appropriateness.
- E2E (Playwright): add paper → plan → start → select → explain → note → review.
- User-study hooks: log events (already collected for memory) to export anonymized interaction traces for the next study round.

## 11. Decisions (formerly open questions)
1. **Accounts**: multi-user with simple username/password accounts (demo-grade, §6.0).
2. **AI expansion in Original mode**: yes, as an on-demand action. Click a paragraph → "✦ Expand" (§5.5, task `expand_paragraph`). It is not a separate render mode.
3. **"You might like" recommendations**: removed for now. Listed as a future feature (§12.1).
4. **Language**: English only. No language setting in the UI, and all prompts and the preview grid are English. Multi-language is a future feature (§12.2); the code keeps a single `LANGUAGE = "en"` constant so it is easy to add.
5. **LLM budget**: every LLM call's tokens and cost are recorded in the backend for later analysis (§6.2.2). Sections render **lazily** by default (current/next ★ section first, the rest when scrolled near). An eager "render all on Start" option exists as a config flag.

## 12. Future features (not in the current build)
Written down so the current design leaves room for them.

### 12.1 Paper recommendations ("You might like")
- **What**: a Library section suggesting papers based on the user's `learn_topics`, known concepts and library.
- **How**: Semantic Scholar Recommendations API seeded with the user's papers (positive) plus a fast-model reranker against the user profile. Each card shows a reason line ("Builds on: Attention Is All You Need", "You want to learn: VLMs"). One-click "+ Add" goes to the Add-paper flow.
- **Hooks already in place**: `papers.s2_id`, `user_concepts`, `learn_topics` in prefs, and an `s2` client in `services/ingest`.
- **To add**: `services/recommend/`, `GET /recommendations`, a `recommend_rerank` task in `models.yaml`, and a Library card row (the old Figma design).

### 12.2 Multiple languages
- **What**: read and get AI help in a language other than English (e.g. Chinese), while the paper stays English.
- **Where language matters**:
  - prefs: `language` field and Preferences UI;
  - `_system.j2`: "Write in {language}";
  - block generation (summaries/expansions translated, original quotes optionally kept in English);
  - definitions cache key (`paper, term, level, language`; the column already exists);
  - the static preview grid (one grid per language, or live generation);
  - UI strings (i18n via `react-i18next`).
- **Hooks already in place**: the `LANGUAGE` constant is passed through `ContextBuilder`, and `definitions.language` exists.
- **Open design question**: should hard terms stay in English with a translated explanation? (Probably yes, for academic reading.)

### 12.4 TODO: use 👍/👎 feedback (parked)
- **Now**: feedback on answers (`target_type=message`) and definitions (`target_type=definition`, with reasons like too_technical / too_basic / wrong / not_what_i_meant) is stored in `feedback` and used only immediately (a 👎 "too technical" re-explains that definition at an easier level). It is **not** written into memory or prompts.
- **Why parked**: dumping individual feedback items (or the answers they refer to) into memory would cost many tokens and add noise.
- **To decide later**: aggregate into a few compact signals instead of examples, e.g. per-user counts → one line like "prefers simpler definitions (5 of 7 👎 were 'too technical')", or nudging the per-topic familiarity in `user_concepts`; decide thresholds, decay over time, and how users see/undo it in "What we remember".
- **Data to analyze first**: export `feedback` (and `llm_calls`) from the user study to see how often and why people vote.

### 12.5 TODO: compare linking granularity for AI-written blocks (cost study)
- **Now (keep)**: AI-expanded / AI-summarized prompts get the section with a tag on every sentence (`[S0412] …`), and every generated sentence returns its source sentence ids. Original mode needs no rewriting and no references (blocks are built from the parse, zero LLM output for text).
- **Alternative to build and compare later (don't replace the current one)**: paragraph-tagged input (`[P0087] …`, no per-sentence tags) and one `src_paragraphs` list per generated block / aside; the server expands paragraph ids to sentence ids so highlights, notes and hover cards keep working.
- **Decide after the full build**, using `llm_calls` token counts on a few papers: input + output tokens per section for both variants, and how much worse (if at all) the hover / "↗ Original" links feel at paragraph level. Could become a config flag (`render.link_granularity: sentence | paragraph`).

### 12.6 TODO: crop a region of a figure and ask about it (was M5, deferred 2026-12-01)
- **Now**: whole figures/tables only — hover a figure → Explain figure / Ask about it / Note. The full figure image (high detail) + caption + the sentences that mention it go to the vision model; the Ask panel shows the figure thumbnail ("Asking about: Figure 2").
- **Later**: crop tool (dashed rectangle on the figure image), server-side crop from the stored high-res image, `figure_region` anchors with normalized rect, region outlines for notes/highlights, and the `figure_ask` task on the `deep` model (already in models.yaml).

### 12.7 TODO: paper sources beyond arXiv
- **Now**: arXiv only (`PM_ALLOWED_SOURCES=["arxiv"]`, the default). arXiv links, IDs and arXiv DOIs (10.48550/arXiv.…) work.
- **Already implemented but disabled** (lightly tested): PDF upload, DOI links (works only when Semantic Scholar knows a free/open-access PDF or an arXiv version), direct PDF links. Enable with `PM_ALLOWED_SOURCES='["arxiv","doi","pdf_url","upload"]'` in backend/.env — the Add page adapts automatically.
- **Before enabling**: test uploads of non-arXiv PDFs (publisher layouts, two-column, scanned → needs OCR), DOI resolution failures and messages, duplicate detection across sources (same paper via DOI and arXiv), and size/time limits.

### 12.3 Other ideas parked for later
- Duplicate a reading with different settings to compare versions.
- Email reminders (in-app only for now).
- Cost dashboard UI (data is recorded from day one; analysis is done offline for now via export).
- Password reset / OAuth (§6.0).
