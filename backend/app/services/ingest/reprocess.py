"""Local developer helper: invalidate a cached paper without orphaning annotations.

Stop the backend first. After this command, restart and add the paper again.
"""
import argparse

from sqlalchemy import select, func

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Paper, Reading


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("paper_id", type=int)
    opts = args.parse_args()
    if not get_settings().dev_mode:
        args.error("Reprocessing is only available in development mode.")
    with SessionLocal() as db:
        paper = db.get(Paper, opts.paper_id)
        if paper is None:
            args.error("Paper not found.")
        if paper.status not in ("ready", "failed"):
            args.error("Paper is not idle. Finish ingestion first.")
        if db.scalar(select(func.count()).select_from(Reading).where(Reading.paper_id == paper.id)):
            args.error("Reading records still reference this paper. Remove it from all libraries first; annotations will be lost when readings are deleted.")
        paper.status = "failed"
        paper.error = "Local developer requested reprocessing. Add the paper again."
        db.commit()
        print(f"Paper {opts.paper_id} marked for reprocessing. Restart backend and add it again.")


if __name__ == "__main__":
    main()
