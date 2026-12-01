# TODO

Open items, roughly in priority order. Design details for the parked features are in [PLAN.md](PLAN.md) §12.

## Next up

- [ ] **Re-run the full browser test suite** after the latest reader changes (no top-bar presentation switch, one section
      written at a time, Done moved to the end of the paper / outline, no hover card, settings restored on
      "Back to previous version"). Backend tests pass (75); the last e2e run was cut short by a slow arXiv / Semantic
      Scholar lookup. Stop `npm run dev` first, then `cd frontend && npm run e2e`.
- [ ] **Time limit on the paper lookup.** Adding a paper can hang at "Looking up the paper…" when arXiv / Semantic
      Scholar is slow (each request has a timeout, but there's no overall deadline). Add an overall limit (e.g. 30 s)
      for the metadata step, then continue with whatever metadata is available — parsing doesn't need it.
- [ ] **Usage export script** (last M8 item). CSV export already exists at `/dev/models` → Export usage CSV; a CLI
      script (`python -m app.scripts.export_usage`) and a short analysis notebook would help the study.
- [ ] **Fill in `backend/config/pricing.yaml`** with gpt-6-luna prices so costs show up (tokens are already recorded).

## Parked features (decide later)

- [ ] **Use 👍/👎 feedback** — stored but deliberately not fed into memory or prompts yet. Decide on compact aggregate
      signals rather than examples. → PLAN.md §12.4
- [ ] **Paragraph-level vs sentence-level linking** for AI-written blocks — build the paragraph-level variant next to the
      current one and compare token cost. → PLAN.md §12.5
- [ ] **Crop part of a figure and ask about it** — only whole figures for now. → PLAN.md §12.6
- [ ] **Paper sources beyond arXiv** — DOI / PDF link / upload are implemented but disabled (`PM_ALLOWED_SOURCES`);
      test before enabling. → PLAN.md §12.7

## Smaller ideas

- [ ] Short-answer quiz questions (graded by the model) in Review; only multiple choice today.
- [ ] Browser / email reminders; reminders only show inside the app today.
- [ ] A separate per-concept familiarity table (the memory lists cover it for now).
- [ ] Paper recommendations ("You might like"), removed from the Figma for now. → PLAN.md §12.1
- [ ] Multiple languages. → PLAN.md §12.2
