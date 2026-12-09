# Papermaxxing

An AI reading companion for academic papers. Add an arXiv paper, tell it what you want from it, and read it
in the original, AI-expanded or AI-summarized form. Every AI-written sentence links back to the original text.
You can highlight, take notes, ask questions, get definitions, track your progress, and review with quizzes.

The full design is in **[PLAN.md](PLAN.md)**; open items are in **[TODO.md](TODO.md)**.

```
backend/    Python 3.11+ · FastAPI · SQLite (SQLAlchemy + Alembic) · DeepSeek Flash · Docling (PDF parsing)
frontend/   React 19 · TypeScript · Vite · Tailwind · TanStack Query
prototype/  The original HTML wireframes
```

---

## 1. Requirements

- **[uv](https://docs.astral.sh/uv/)** — Python package manager (it installs the right Python for you)
- **Node.js 20+** and npm
- A **DeepSeek API key** for AI features
- About 3 GB of disk space — Docling (the PDF layout parser) pulls in PyTorch and downloads its models on first use
- Google Chrome — only for the end-to-end tests
- **Docker** (optional) — enables isolated LaTeXML conversion of original TeX when arXiv HTML is unavailable. Build the converter image once from `backend`: `docker build -t papermaxxing-latexml:local - < latexml.Dockerfile`. If Docker or the image is unavailable, PDF parsing still works. LaTeXML is the sole TeX converter; no Pandoc or pylatexenc installation is needed. The build reads only the Dockerfile from stdin, not the backend directory. After building, optionally run `PM_TEST_LATEXML=1 uv run pytest tests/test_arxiv_ingest.py -v` from `backend` to exercise an actual isolated TeX-to-HTML conversion.

## 2. First-time setup

```bash
git clone https://github.com/Lunsim/Papermaxxing.git
cd Papermaxxing

# Backend
cd backend
uv sync                               # install Python dependencies (first time takes a few minutes)
uv run playwright install chromium    # local rendering of complex SVG figures
cp .env.example .env                  # then edit .env — see "Configuration" below
uv run alembic upgrade head           # create the database (backend/data/papermaxxing.db)
uv run python -m app.scripts.seed     # optional: a demo account, demo / demo

# Frontend
cd ../frontend
npm install
```

## 3. Run

Two terminals:

```bash
# Terminal 1 — API on http://localhost:8000 (interactive API docs at http://localhost:8000/docs)
cd backend
uv run uvicorn app.main:app --reload --reload-dir app --port 8000

# Terminal 2 — the app on http://localhost:5173
cd frontend
npm run dev
```

Open **http://localhost:5173**, create an account (or log in with `demo` / `demo`), and add a paper with an
arXiv link such as `https://arxiv.org/abs/1706.03762`.

> New arXiv imports try arXiv HTML → original TeX archive (LaTeXML in a network-disabled Docker container) → Docling → PyMuPDF. The PDF is retained for thumbnails. HTML/TeX imports preserve paragraphs, headings, simple structured tables and supported original figure assets. Failed individual panels/tables are marked in the reader rather than discarding the entire document. TeX annotations are preserved as inline or display math and rendered in the reader with KaTeX; unsupported expressions retain their source text. Page locations may be unknown. Document-level failures fall back to the next parser. Existing imports are reused to preserve notes and sentence IDs. For local development only, remove the paper from all libraries, stop the backend, and run `uv run python -m app.services.ingest.reprocess PAPER_ID` from `backend`; restart and add the same paper again. This refuses to invalidate papers with reading records or active ingestion. The stored `source.json` and paper API report the selected parser (`arxiv-html`, `arxiv-latexml` (older cached imports may report `arxiv-tex`), `docling@…`, or `pymupdf`).
>
> Complex SVG rendering uses local headless Chromium via Playwright. PNG/JPEG and supported SVGs still render locally with the existing fast renderer. Install Chromium with `uv run playwright install chromium` from `backend` (Linux may also need `uv run playwright install --with-deps chromium`). No API key or external rendering service is used. The browser is launched with its OS sandbox enabled; figure scripts, external requests and downloads are blocked. A single browser is reused per structured parse, with a fresh offline context per figure. The limit is 100 browser-rendered panels per structured parsing attempt (`PM_CHROMIUM_SVG_MAX_PANELS`; 0 disables). Unrenderable panels retain placeholders. For a real Chromium smoke test, run `PM_TEST_CHROMIUM=1 uv run pytest tests/test_chromium_render.py -v`. The parser order is unchanged. Use the guarded reprocess command above to refresh an existing paper.
>
> The first PDF fallback may take longer while Docling downloads its models.

Stop each server with **Ctrl+C**. Data lives in `backend/data/` (database, parsed papers, memory files).

---

## 4. Configuration

### 4.1 `backend/.env`

Set `DEEPSEEK_API_KEY` to use the default AI features. Settings with a `PM_` prefix belong to the app.

| Setting | Default | What it does |
|---|---|---|
| `DEEPSEEK_API_KEY` | — | Enables the default DeepSeek Flash model. Plans can fall back to rules without a key. |
| `GEMINI_API_KEY` | — | Used for an explicit Gemini model override. |
| `OPENAI_API_KEY` | — | Used when a model alias or task selects an `openai/<model>` reference. |
| `S2_API_KEY` | — | Free [Semantic Scholar](https://www.semanticscholar.org/product/api) key. Makes TLDR / metadata lookups reliable (the keyless pool is often rate-limited). |
| `PM_SESSION_SECRET` | `dev-only-change-me` | Signs the login cookie. **Change it** for any shared deployment. |
| `PM_SESSION_MAX_AGE_DAYS` | `30` | How long a login lasts. |
| `PM_DATA_DIR` | `backend/data` | Where the database, papers, figures and memory files are stored. |
| `PM_DATABASE_URL` | SQLite in `PM_DATA_DIR` | Any SQLAlchemy URL (e.g. Postgres) if you outgrow SQLite. |
| `PM_ALLOWED_SOURCES` | `["arxiv"]` | Ways to add a paper. Also implemented but not yet well tested: `"doi"`, `"pdf_url"`, `"upload"` — e.g. `PM_ALLOWED_SOURCES='["arxiv","upload"]'`. The Add page adapts. |
| `PM_PARSER` | `docling` | PDF fallback only: `docling` (better layout, tables, figures) or `pymupdf` (fast, no ML). |
| `PM_PARSE_TIMEOUT` | `300` | Seconds before a stalled Docling parse falls back to the fast parser. |
| `PM_DEV_MODE` | `false` | Enables the developer model page and usage export. |
| `PM_STUDY_FEEDBACK` | `false` | Shows optional thumbs-up and thumbs-down on AI answers for study feedback. |
| `PM_DEV_AUTO_LOGIN` | — | e.g. `demo`: skips the login page while developing. **Never** use in a shared deployment. |
| `PM_LLM_FAKE` | `false` | `1` = a fake model that returns empty-but-valid answers (tests / offline demos). |
| `PM_MODEL__<TASK>` | — | Override one task's model, e.g. `PM_MODEL__EXPLAIN=fast` or `PM_MODEL__EXPLAIN=deepseek/deepseek-flash`. |
| `PM_CORS_ORIGINS` | `localhost:5173` | Only needed if the frontend is served from another origin. |

### 4.2 Which model does what — `backend/config/models.yaml`

Code never names a model. Each AI task (plan, explain, ask, render_summarized, define_short, memory_update, …) is
mapped to an alias, and the aliases to models:

```yaml
aliases:
  fast: deepseek/deepseek-flash
  main: deepseek/deepseek-flash
  deep: deepseek/deepseek-flash
tasks:
  explain: { model: main, max_tokens: 1200 }
  define_short: { model: fast, max_tokens: 300 }
  # …
```

- Change an alias to move every task that uses it; change a task line to move just that task.
- If a previous demo used OpenAI overrides, reset those tasks to the YAML default from **Developer: models**. Saved overrides take precedence over the aliases in this file.
- `reasoning_effort` (default `low`) and `max_tokens` can be set per task.
- You can also switch a task's model live with `PM_DEV_MODE=true` at **/dev/models** (user menu → Developer: models), compare models side by side, and see calls / tokens per task.

### 4.3 Cost tracking — `backend/config/pricing.yaml`

Every AI call is recorded in the `llm_calls` table (task, model, tokens, cached tokens, latency, user, paper).
To see costs, add your models' prices (USD per 1M tokens):

```yaml
version: "2026-12-01"
models:
  "openai/gpt-6-luna": { input: 0.00, cached_input: 0.00, output: 0.00 }
```

Export everything as CSV from **/dev/models → Export usage CSV** (or `GET /api/dev/usage/export.csv`).

### 4.4 Other config files

| File | What it is |
|---|---|
| `backend/config/topics.yaml` | Topic list for the Preferences topic pickers (users can still type their own). |
| `frontend/src/data/preview-grid.json` | Pre-generated samples for the instant preview on the Preferences page. Rebuild after changing models or the preview prompt: `cd backend && uv run python -m app.scripts.build_preview_grid` |

---

## 5. What's in the app

- **Library** — your papers with progress; search across papers, notes and conversations.
- **Add paper** — arXiv link → TLDR + abstract → your goal, familiarity (✦ Ask Me quiz), time → an editable AI reading plan with a goal-fit warning → start.
- **Reader**
  - Original / AI-expanded / AI-summarized (changed in ⚙ Paper settings → Save; the previous version is kept). Sections are written one at a time as you reach them.
  - “↗ Original” shows the source of any AI-written text. References in answers take you to the cited passage.
  - Under **Paper settings → Advanced options**, choose whole-paragraph or exact-sentence citation highlights, or use your account default.
  - Underlined terms use your paper familiarity and your saved background. Click a term for a short definition, “Explain more”, or feedback.
  - Under **Paper settings → Advanced options**, turn off **Use my preferences** to edit or clear the custom explanation instructions for this paper.
  - Select text → Highlight / Note / Explain / Ask (keys H / N / E / A). Explain and Ask stream answers with per-answer length / depth / sources and keep a conversation history. **Paper only** is the default. Choose **+ Web** to search via DeepSeek before generating the reply, with provider-supplied source links. DeepSeek bills successful direct searches separately.
  - Figures → Explain / Ask / Note (the image is sent to the model).
  - Outline with plan markers, section checkmarks, and a goal checklist. The Reader and Library show progress through the sections marked Read or Skim and the checklist items for your reading goal. Reading status is **Unread**, **In progress**, or **Complete**. Use **Mark complete → Review** when you finish.
  - Press **?** for keyboard shortcuts.
- **Review** — per paper and scope: Quiz (3 at a time, spaced repetition) and Sum it up, notes, and concepts.
- **My preferences** — your defaults with a live preview, day / night mode, and the editable memory the AI keeps about you.

---

## 6. Developer tasks

| Task | Command |
|---|---|
| Backend tests (fast, no AI, no network) | `cd backend && uv run pytest` |
| End-to-end browser tests (real backend with throwaway data, real AI and network; uses Chrome) | `cd frontend && npm run e2e` |
| Just shortcuts / error states / search (almost no AI) | `cd frontend && npx playwright test e2e/m8.spec.ts` |
| Type-check + production build | `cd frontend && npm run build` |
| Lint | `cd frontend && npm run lint` |
| Regenerate frontend API types after changing backend routes | `cd frontend && npm run gen:api` |
| New DB migration after changing models | `cd backend && uv run alembic revision --autogenerate -m "what changed" && uv run alembic upgrade head` |
| Repair words split across lines in already-parsed papers | `cd backend && uv run python -m app.scripts.repair_split_words` |

> The e2e tests start their own servers on ports 8010 / 5174. Stop `npm run dev` first — Vite refuses to run two dev servers for one project.

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| “Can't reach the server” | The backend isn't running (terminal 1), or crashed — check its output. |
| “AI isn't available right now” | Missing `OPENAI_API_KEY`, no credits left, or a model ID in `models.yaml` your key can't use. The message says which. |
| Adding a paper hangs at “Looking up the paper…” | arXiv / Semantic Scholar is slow or rate-limiting. Retry, or add an `S2_API_KEY`. |
| A paper fails to parse | Press **Retry** on the Add page. Set `PM_PARSER=pymupdf` to skip Docling. |
| Login doesn't stick | Use `http://localhost:5173` (the dev server proxies `/api`, so the cookie is same-origin). |
| Changed a backend model and the frontend types are wrong | `cd frontend && npm run gen:api` |

## 8. Project layout

```
backend/app/
  api/         FastAPI routes (auth, papers, readings, renders, interactions, review, search, progress, dev)
  core/        settings, database, auth
  models/      SQLAlchemy tables
  schemas/     request / response models
  services/
    ingest/    metadata, PDF download, Docling / PyMuPDF parsing → sentence-tagged source
    llm/       model config, OpenAI provider, cost recording
    context.py shared prompt builder + run_task()
    rendering.py, planning.py, interactions.py, memory.py, progress.py, review.py
backend/config/   models.yaml, pricing.yaml, topics.yaml
backend/migrations/  Alembic migrations
frontend/src/
  pages/       Library, Add paper, Reader, Review, Preferences, Welcome, Auth, Dev models
  components/  reader/, plan/, prefs/, ui/
  lib/         API hooks and helpers
frontend/e2e/  Playwright tests
```
