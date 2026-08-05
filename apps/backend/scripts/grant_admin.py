"""Grant NATIONAL_ADMIN to a local user, creating it when requested.

Resolves the target by canonical username. Idempotent: only grants when the user
currently has zero role assignments; an already-roled user is left untouched.
If the user does not exist, set SIMS_ADMIN_PASSWORD to create the local identity
first, then grant it.

    DB_URL=sqlite:///./.local/sims-dev.db python scripts/grant_admin.py admin
    SIMS_ADMIN_PASSWORD='ChangeMe123!' DB_URL=sqlite:///./.local/sims-dev.db \
        python scripts/grant_admin.py admin
    # inside docker compose:
    docker compose exec -T -e PYTHONPATH=/app -e SIMS_ADMIN_PASSWORD -w /app backend \
        python scripts/grant_admin.py admin
"""

import os
import sys

# Make the project root importable whether run as `python scripts/grant_admin.py`
# locally or inside the container (mirrors app/alembic/env.py).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlmodel import Session  # noqa: E402

import app.models  # noqa: F401,E402  (register metadata before queries)
from app.core.config import settings
from app.core.database import create_configured_engine
from app.services.audit_service import record_registered
from app.services.auth import grant_national_admin
from app.services.local_auth import create_local_identity, get_user_by_username


def main(ident: str) -> int:
    username = ident.strip().casefold()
    engine = create_configured_engine(settings.DB_URL)
    with Session(engine) as db:
        user = get_user_by_username(db, username)
        created = False
        if user is None:
            password = os.getenv("SIMS_ADMIN_PASSWORD")
            if not password:
                print(f"No local user found for {ident!r}. Set SIMS_ADMIN_PASSWORD to create it.")
                return 1
            try:
                user = create_local_identity(
                    db,
                    username=username,
                    password=password,
                    email=os.getenv("SIMS_ADMIN_EMAIL"),
                    allow_bootstrap=False,
                    commit=False,
                )
            except ValueError as exc:
                print(f"Cannot create local user: {exc}")
                return 1
            created = True
            record_registered(
                db,
                action="user.create.system",
                entity_type="user",
                entity_id=user.id,
                actor_id="system",
                field="username",
                new_value=user.username,
            )
            print(f"Created local user {user.username}.")
        granted = grant_national_admin(db, user, actor_id="system", commit=False)
        if granted:
            db.commit()
            print(f"Granted NATIONAL_ADMIN to {user.username}.")
        elif created:
            db.rollback()
            print(f"Cannot grant NATIONAL_ADMIN to newly created user {user.username}.")
            return 1
        else:
            db.commit()
            print(f"Skipped: {user.username} already has role assignments — nothing to do.")
        return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python scripts/grant_admin.py <username>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
