"""Tests for repository-level runtime SQL table reference validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPT_ROOT = Path(__file__).resolve().parents[4] / "scripts"
sys.path.insert(0, str(SCRIPT_ROOT))

from validate_schema_refs import main, validate_schema_refs  # noqa: E402, I001


pytestmark = pytest.mark.unit


def _write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _model(root: Path) -> None:
    _write(
        root,
        "apps/backend/app/models/widget.py",
        "from sqlmodel import SQLModel\n\n"
        "class Widget(SQLModel, table=True):\n"
        '    __tablename__ = "widget"\n',
    )


def test_validator_accepts_known_tables_and_ignores_non_sql_text(tmp_path: Path, capsys) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        '''"""SELECT id FROM docstring_table"""
# SELECT id FROM comment_table
message = "This text mentions FROM message_table, but is not SQL"
known = "SELECT id FROM widget"
sqlite_metadata = "SELECT name FROM sqlite_master"
quoted_value = "SELECT 'FROM value_table' AS label FROM widget"
dynamic_table = "widget"
dynamic = f"SELECT id FROM {dynamic_table}"
''',
    )

    assert validate_schema_refs(tmp_path) == []
    assert main(["--repo-root", str(tmp_path)]) == 0
    assert "PASS" in capsys.readouterr().out


def test_validator_evaluates_only_static_string_concatenation(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'static = "SELECT id FROM " + "missing_table"\n'
        'suffix = "_archive"\n'
        'dynamic = "SELECT id FROM widget" + suffix\n'
        'non_string = "SELECT id FROM another_table" + 1\n',
    )

    findings = validate_schema_refs(tmp_path)

    assert [(finding.line, finding.table) for finding in findings] == [(1, "missing_table")]


def test_validator_reports_replace_into_table(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'query = "REPLACE INTO missing_table (id) VALUES (:id)"\n',
    )

    findings = validate_schema_refs(tmp_path)

    assert [(finding.line, finding.table) for finding in findings] == [(1, "missing_table")]


def test_validator_does_not_allow_non_model_tablename_assignments(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'class LegacyRecord:\n    __tablename__ = "missing_table"\n'
        'query = "SELECT id FROM missing_table"\n',
    )

    findings = validate_schema_refs(tmp_path)

    assert [(finding.line, finding.table) for finding in findings] == [(3, "missing_table")]


def test_validator_masks_keywords_inside_quoted_values_and_keeps_quoted_tables(
    tmp_path: Path,
) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'value = "SELECT \\"FROM value_table\\" AS label FROM widget"\n'
        'table = "SELECT id FROM \\"missing_table\\""\n',
    )

    findings = validate_schema_refs(tmp_path)

    assert [(finding.line, finding.table) for finding in findings] == [(2, "missing_table")]


def test_validator_masks_quoted_aliases_after_tables(tmp_path: Path) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        """query = 'SELECT id FROM widget AS "FROM missing_table"'
""",
    )

    assert validate_schema_refs(tmp_path) == []


def test_validator_uses_dedicated_update_matching(tmp_path: Path) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'query = "UPDATE OR REPLACE widget SET name = :name"\n',
    )

    assert validate_schema_refs(tmp_path) == []


def test_validator_masks_leading_sql_comments_before_prefix_detection(tmp_path: Path) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'line_comment = """-- explain query\nSELECT id FROM missing_line_table"""\n'
        'block_comment = """/* explain query */ SELECT id FROM missing_block_table"""\n',
    )

    findings = validate_schema_refs(tmp_path)

    assert [(finding.line, finding.table) for finding in findings] == [
        (2, "missing_line_table"),
        (3, "missing_block_table"),
    ]


def test_validator_excludes_cte_names_from_physical_table_findings(tmp_path: Path) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        '''query = """WITH recent AS (
    SELECT id FROM widget
)
SELECT id FROM recent"""
''',
    )

    assert validate_schema_refs(tmp_path) == []


def test_validator_skips_dynamic_identifier_fragments(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'suffix = "_archive"\nquery = f"SELECT id FROM widget{suffix}"\n',
    )

    assert validate_schema_refs(tmp_path) == []


def test_validator_reports_unknown_runtime_table_and_json_cli(tmp_path: Path, capsys) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'from sqlalchemy import text\nquery = text("SELECT id FROM missing_table")\n',
    )

    assert main(["--repo-root", str(tmp_path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["findings"] == [
        {"file": "apps/backend/app/runtime.py", "line": 2, "table": "missing_table"}
    ]


def test_validator_excludes_migrations_and_tests(tmp_path: Path) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'query = "SELECT id FROM widget"\n',
    )
    _write(
        tmp_path,
        "apps/backend/app/alembic/versions/legacy.py",
        'query = "SELECT id FROM migration_only_table"\n',
    )
    _write(
        tmp_path,
        "apps/backend/app/tests/test_legacy.py",
        'query = "SELECT id FROM test_only_table"\n',
    )

    assert validate_schema_refs(tmp_path) == []


def test_validator_reports_sql_table_line(tmp_path: Path) -> None:
    _model(tmp_path)
    _write(
        tmp_path,
        "apps/backend/app/runtime.py",
        'query = text("""SELECT id\nFROM missing_table""")\n',
    )

    findings = validate_schema_refs(tmp_path)

    assert [(finding.line, finding.table) for finding in findings] == [(2, "missing_table")]
