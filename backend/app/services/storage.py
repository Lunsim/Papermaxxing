"""File layout on disk (PLAN.md §4.5).

data/papers/{paper_id}/original.pdf · source.json · figures/*.png · thumb.png
"""

import json
from pathlib import Path

from app.core.config import get_settings
from app.schemas.source import SourceDoc


def paper_dir(paper_id: int) -> Path:
    d = get_settings().data_dir / "papers" / str(paper_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def pdf_path(paper_id: int) -> Path:
    return paper_dir(paper_id) / "original.pdf"


def figures_dir(paper_id: int) -> Path:
    d = paper_dir(paper_id) / "figures"
    d.mkdir(exist_ok=True)
    return d


def thumb_path(paper_id: int) -> Path:
    return paper_dir(paper_id) / "thumb.png"


def source_path(paper_id: int) -> Path:
    return paper_dir(paper_id) / "source.json"


def save_source(doc: SourceDoc) -> None:
    source_path(doc.paper_id).write_text(doc.model_dump_json(), encoding="utf-8")


def load_source(paper_id: int) -> SourceDoc | None:
    p = source_path(paper_id)
    if not p.exists():
        return None
    return SourceDoc.model_validate(json.loads(p.read_text(encoding="utf-8")))
