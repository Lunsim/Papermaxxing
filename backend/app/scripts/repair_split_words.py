"""Repair words broken across lines ("Experi-ments") in papers that were already parsed.
Only text changes; sentence IDs stay the same, so notes, highlights and citations keep working.

Run from backend/:  uv run python -m app.scripts.repair_split_words
"""

from app.core.config import get_settings
from app.services import storage
from app.services.ingest.builder import repair_split_words


def main() -> None:
    root = get_settings().data_dir / "papers"
    for d in sorted(p for p in root.iterdir() if p.is_dir() and p.name.isdigit()) if root.exists() else []:
        doc = storage.load_source(int(d.name))
        if doc is None:
            continue
        n = repair_split_words(doc)
        if n:
            storage.save_source(doc)
        print(f"paper {d.name}: joined {n} split words")


if __name__ == "__main__":
    main()
