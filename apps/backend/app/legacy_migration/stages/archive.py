"""Migration stage for the encrypted retired-data archive."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from app.legacy_migration.archive import ArchiveError, create_archive
from app.legacy_migration.types import RunStatus, StageResult


def run_archive_stage(
    context: Any,
    source: sqlite3.Connection,
    *,
    destination: Path,
    passphrase_file: Path,
    mapping_bundle: Any | None = None,
    media_root: Path | None = None,
) -> StageResult:
    """Build one encrypted archive after all import stages have completed."""
    try:
        create_archive(
            source,
            destination,
            passphrase_file,
            mapping_bundle=mapping_bundle or getattr(context, "mapping_bundle", None),
            media_root=media_root or getattr(context, "source_media_root", None),
            context=context,
        )
    except ArchiveError as error:
        return StageResult("archive", RunStatus.FAILED, error=str(error))
    except Exception as error:
        return StageResult("archive", RunStatus.FAILED, error=str(error))
    return StageResult("archive", RunStatus.SUCCEEDED, processed=1)


migrate_archive = run_archive_stage


def archive_decision_issues(source: sqlite3.Connection) -> tuple[Any, ...]:
    """Retired rows have no review decisions; all are retained as evidence."""
    del source
    return ()


__all__ = ["archive_decision_issues", "migrate_archive", "run_archive_stage"]
