"""Repository-backed Alembic revision discovery for legacy migration checks."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def current_alembic_heads() -> tuple[str, ...]:
    """Return all Alembic heads defined by this backend checkout."""
    backend_root = Path(__file__).resolve().parents[2]
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "app" / "alembic"))
    return tuple(ScriptDirectory.from_config(config).get_heads())


def current_alembic_head() -> str:
    """Return the only supported Alembic head, rejecting multiple heads."""
    heads = current_alembic_heads()
    if len(heads) != 1:
        raise RuntimeError(f"expected one Alembic head, found {len(heads)}")
    return heads[0]
