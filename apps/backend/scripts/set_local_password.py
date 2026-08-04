"""Set a local password for an existing user.

Use this during provider cutover for migrated users that already have `user` rows
but no local credential yet. Password is read from SIMS_LOCAL_PASSWORD so it does
not appear in process arguments.

    SIMS_LOCAL_PASSWORD='ChangeMe123!' DB_URL=sqlite:///./.local/sims-dev.db \
        python scripts/set_local_password.py admin
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlmodel import Session  # noqa: E402

import app.models  # noqa: F401,E402
from app.core.config import settings
from app.core.database import create_configured_engine
from app.services.local_auth import (
    ensure_local_credential,
    get_user_by_username,
    revoke_all_user_sessions,
)


def main(ident: str) -> int:
    password = os.getenv("SIMS_LOCAL_PASSWORD")
    if not password:
        print("Set SIMS_LOCAL_PASSWORD to the password to store.")
        return 1

    username = ident.strip().casefold()
    engine = create_configured_engine(settings.DB_URL)
    with Session(engine) as db:
        user = get_user_by_username(db, username)
        if user is None:
            print(f"No local user found for {ident!r}.")
            return 1
        try:
            ensure_local_credential(db, user, password)
        except ValueError as exc:
            print(f"Cannot set local password: {exc}")
            return 1
        # Host/console break-glass: revoke existing sessions after credential replace.
        revoke_all_user_sessions(db, user)
        print(f"Set local password for {user.username} and revoked sessions.")
        return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python scripts/set_local_password.py <username>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
