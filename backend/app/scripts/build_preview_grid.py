"""Precompute the Preferences live preview (PLAN.md §5.2) so it switches instantly.

Writes frontend/src/data/preview-grid.json with:
  render[presentation][familiarity][style]  -> segments      (expanded / summarized)
  explain[length][familiarity][style]       -> text
Combinations not in the grid (several styles, a custom style) use the live endpoint.

Run from backend/ (needs AI configured):  uv run python -m app.scripts.build_preview_grid
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.core.config import BACKEND_DIR
from app.schemas.reading import PreviewRequest
from app.services import preview

OUT = BACKEND_DIR.parent / "frontend" / "src" / "data" / "preview-grid.json"
LEVELS = ["new", "some", "expert"]
STYLES = ["plain", "examples", "math"]


def main() -> None:
    jobs = []
    for pres in ["expanded", "summarized"]:
        for lv in LEVELS:
            for st in STYLES:
                jobs.append(("render", pres, lv, st))
    for length in ["short", "medium", "long"]:
        for lv in LEVELS:
            for st in STYLES:
                jobs.append(("explain", length, lv, st))

    def run(job):
        kind, a, lv, st = job
        req = PreviewRequest(presentation=a if kind == "render" else "expanded", familiarity=lv, explain_with=[st])
        if kind == "render":
            out = preview.render_preview(preview.SAMPLE_PASSAGE, req, title=preview.SAMPLE_TITLE)
            if out.source != "ai":
                raise RuntimeError(out.note)
            return job, [s.model_dump() for s in out.segments]
        return job, preview.explain_preview(a, req)

    grid: dict = {"sample": {"title": preview.SAMPLE_TITLE, "passage": preview.SAMPLE_PASSAGE, "selection": preview.SAMPLE_SELECTION}, "render": {}, "explain": {}}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for (kind, a, lv, st), value in pool.map(run, jobs):
            grid[kind].setdefault(a, {}).setdefault(lv, {})[st] = value
            print("done", kind, a, lv, st)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(grid, indent=1, ensure_ascii=False))
    print(f"wrote {OUT} ({len(jobs)} variants)")


if __name__ == "__main__":
    main()
