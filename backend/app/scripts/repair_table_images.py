"""Fill failed table placeholders from PDF crops; preserve all source IDs.

Run from backend: uv run python -m app.scripts.repair_table_images PAPER_ID
"""
import argparse
import shutil
from datetime import datetime

import pymupdf as fitz

from app.services import storage
from app.services.ingest.pdf_tables import TABLE_UNAVAILABLE, locate_table


def repair(paper_id: int) -> int:
    source = storage.load_source(paper_id)
    if source is None:
        raise ValueError("Paper has no parsed source")
    count = 0
    with fitz.open(storage.pdf_path(paper_id)) as pdf:
        for figure in source.figures:
            if figure.kind != "table" or figure.image or figure.table_markdown != TABLE_UNAVAILABLE:
                continue
            location = locate_table(pdf, figure.caption or "")
            if location is None:
                continue
            page, rect = location
            region = (fitz.Rect(rect) + (-2, -2, 2, 2)) & pdf[page - 1].rect
            pix = pdf[page - 1].get_pixmap(clip=region, dpi=200)
            name = f"{figure.id}-pdf.png"
            pix.save(storage.figures_dir(paper_id) / name)
            figure.image, figure.width, figure.height = name, pix.width, pix.height
            figure.page, figure.table_markdown = page, None
            count += 1
    if count:
        path = storage.source_path(paper_id)
        backup = path.with_name(f"source.before-table-images-{datetime.now():%Y%m%d-%H%M%S-%f}.json")
        shutil.copy2(path, backup)
        temporary = path.with_suffix(".repair.tmp")
        temporary.write_text(source.model_dump_json(), encoding="utf-8")
        temporary.replace(path)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paper_id", type=int)
    args = parser.parse_args()
    print(f"Repaired {repair(args.paper_id)} table image(s).")
