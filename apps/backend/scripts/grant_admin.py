"""Grant NATIONAL_ADMIN to a user — bootstrap fallback for when the Clerk
webhook isn't easily reachable (e.g. local dev without ngrok).

Resolves the target by clerk_user_id first, then by email. Idempotent: only
grants when the user currently has zero role assignments (same rule as the
BOOTSTRAP_ADMIN_EMAILS webhook path); an already-roled user is left untouched.
The user must have signed in at least once so a User row exists.

    DB_URL=sqlite:///./.local/sims.db python scripts/grant_admin.py you@example.com
    # inside docker compose:
    docker compose exec -T -e PYTHONPATH=/app -w /app app \
        python scripts/grant_admin.py you@example.com
"""

import os
import sys

# Make the project root importable whether run as `python scripts/grant_admin.py`
# locally or inside the container (mirrors app/alembic/env.py).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlmodel import Session, select  # noqa: E402

import app.models  # noqa: F401,E402  (register metadata before queries)
from app.core.config import settings
from app.core.database import create_configured_engine
from app.models.user import User
from app.services.auth import grant_national_admin


def main(ident: str) -> int:
    engine = create_configured_engine(settings.DB_URL)
    with Session(engine) as db:
        user = (
            db.exec(select(User).where(User.clerk_user_id == ident)).first()
            or db.exec(select(User).where(User.email == ident)).first()
        )
        if user is None:
            print(f"No user found for {ident!r}. Ask them to sign in once first.")
            return 1
        if grant_national_admin(db, user):
            print(f"Granted NATIONAL_ADMIN to {user.email} ({user.clerk_user_id}).")
        else:
            print(f"Skipped: {user.email} already has role assignments — nothing to do.")
        return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python scripts/grant_admin.py <clerk_user_id_or_email>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
