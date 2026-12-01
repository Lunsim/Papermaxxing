"""Create the demo account (demo / demo) if it doesn't exist.

Run from backend/:  uv run python -m app.scripts.seed
"""

from sqlalchemy import select

from app.core.auth import create_user
from app.core.db import SessionLocal
from app.models import User


def main() -> None:
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.username == "demo")):
            print("demo user already exists")
            return
        user = create_user(db, "demo", "demo")
        user.display_name = "Demo"
        db.commit()
        print(f"created demo user (id={user.id}) — log in with demo / demo")


if __name__ == "__main__":
    main()
