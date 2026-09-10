"""Validate literal runtime SQL table references against SQLModel tables."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT_PARTS = ("apps", "backend", "app")
EXCLUDED_DIRECTORIES = frozenset({"alembic", "tests", "legacy_migration"})
EXCLUDED_FILES = frozenset({"server_backup.py"})
SQLITE_SYSTEM_TABLES = frozenset(
    {
        "sqlite_master",
        "sqlite_schema",
        "sqlite_temp_master",
        "sqlite_temp_schema",
        "sqlite_sequence",
    }
)
MAX_RUNTIME_FILES = 10_000
MAX_SOURCE_BYTES = 2_000_000

_IDENTIFIER = r"(?:`[^`]+`|\"[^\"]+\"|\[[^\]]+\]|[A-Za-z_][A-Za-z0-9_$]*)"
_TABLE_REFERENCE_RE = re.compile(
    rf"\b(?:FROM|JOIN|INTO|REFERENCES)\s+"
    rf"(?P<table>{_IDENTIFIER}(?:\s*\.\s*{_IDENTIFIER})?)",
    re.IGNORECASE,
)
_UPDATE_REFERENCE_RE = re.compile(
    rf"\bUPDATE(?:\s+OR\s+(?:ROLLBACK|ABORT|REPLACE|FAIL|IGNORE))?\s+"
    rf"(?P<table>{_IDENTIFIER}(?:\s*\.\s*{_IDENTIFIER})?)",
    re.IGNORECASE,
)
_DDL_REFERENCE_RE = re.compile(
    rf"\b(?:ALTER|CREATE|DROP|TRUNCATE)\s+"
    rf"(?:TEMP(?:ORARY)?\s+)?TABLE\s+"
    rf"(?:IF\s+(?:NOT\s+)?EXISTS\s+)?"
    rf"(?P<table>{_IDENTIFIER}(?:\s*\.\s*{_IDENTIFIER})?)",
    re.IGNORECASE,
)
_SQL_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"SELECT\b|WITH\b|"
    rf"INSERT(?:\s+OR\s+\w+)?\s+INTO\b|"
    r"REPLACE\s+INTO\b|"
    rf"UPDATE(?:\s+OR\s+(?:ROLLBACK|ABORT|REPLACE|FAIL|IGNORE))?\s+"
    rf"{_IDENTIFIER}(?:\s*\.\s*{_IDENTIFIER})?\s+SET\b|"
    r"DELETE(?:\s+[A-Za-z_][A-Za-z0-9_$]*)?\s+FROM\b|"
    r"(?:ALTER|CREATE|DROP|TRUNCATE)\s+(?:TEMP(?:ORARY)?\s+)?TABLE\b|"
    r"(?:(?:LEFT|RIGHT|FULL|INNER|OUTER|CROSS)\s+)?JOIN\b|"
    r"(?:FROM|WHERE|AND|OR|ON|EXISTS)\b|"
    r"\(\s*SELECT\b)",
    re.IGNORECASE,
)
_VALID_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_CTE_DECLARATION_RE = re.compile(
    rf"\s*(?P<name>{_IDENTIFIER})\s*"
    rf"(?:\([^)]*\)\s*)?AS\s*\(",
    re.IGNORECASE,
)
_WITH_PREFIX_RE = re.compile(r"^\s*WITH(?:\s+RECURSIVE)?\b", re.IGNORECASE)
_TABLE_QUOTE_PREFIX_RE = re.compile(
    r"(?:\b(?:FROM|JOIN|INTO|REFERENCES)\s+|"
    r"\bUPDATE(?:\s+OR\s+(?:ROLLBACK|ABORT|REPLACE|FAIL|IGNORE))?\s+|"
    r"\b(?:ALTER|CREATE|DROP|TRUNCATE)\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+"
    r"(?:IF\s+(?:NOT\s+)?EXISTS\s+)?)"
    r"(?:[A-Za-z_][A-Za-z0-9_$]*\s*\.\s*)*$",
    re.IGNORECASE,
)
_DYNAMIC_MARKER = "\x00"


class SchemaReferenceError(RuntimeError):
    """Raised when validator input cannot be inspected safely."""


@dataclass(frozen=True, order=True)
class SchemaReferenceFinding:
    """One unknown table reference in runtime source."""

    file: str
    line: int
    table: str


def _runtime_python_files(app_root: Path) -> list[Path]:
    paths: list[Path] = []
    for path in app_root.rglob("*.py"):
        if not path.is_file():
            continue
        if path.name in EXCLUDED_FILES or EXCLUDED_DIRECTORIES.intersection(
            path.relative_to(app_root).parts
        ):
            continue
        paths.append(path)
        if len(paths) > MAX_RUNTIME_FILES:
            raise SchemaReferenceError(
                f"runtime Python file count exceeds {MAX_RUNTIME_FILES}"
            )
    paths.sort()
    return paths


def _parse_source(path: Path) -> tuple[str, ast.AST]:
    raw = path.read_bytes()
    if len(raw) > MAX_SOURCE_BYTES:
        raise SchemaReferenceError(
            f"source file exceeds {MAX_SOURCE_BYTES} bytes: {path}"
        )
    try:
        source = raw.decode("utf-8")
        return source, ast.parse(source, filename=str(path))
    except (UnicodeDecodeError, SyntaxError) as exc:
        raise SchemaReferenceError(f"cannot parse {path}: {exc}") from exc


def _docstring_nodes(tree: ast.AST) -> set[ast.AST]:
    nodes: set[ast.AST] = set()
    containers = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, containers) or not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            nodes.add(first.value)
    return nodes


def _declared_table(value: ast.AST) -> str | None:
    if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
        return None
    table = value.value.strip()
    return table.lower() if _VALID_IDENTIFIER_RE.fullmatch(table) else None


def _declared_tables(parsed: Sequence[tuple[Path, str, ast.AST]]) -> set[str]:
    tables: set[str] = set()
    for _, _, tree in parsed:
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if not any(
                keyword.arg == "table"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in node.keywords
            ):
                continue
            for member in node.body:
                target: ast.AST | None = None
                value: ast.AST | None = None
                if isinstance(member, ast.Assign) and len(member.targets) == 1:
                    target, value = member.targets[0], member.value
                elif isinstance(member, ast.AnnAssign):
                    target, value = member.target, member.value
                if (
                    isinstance(target, ast.Name)
                    and target.id == "__tablename__"
                    and value is not None
                ):
                    table = _declared_table(value)
                    if table is not None:
                        tables.add(table)
    return tables


def _normalise_table(raw: str) -> str | None:
    parts = [part.strip() for part in raw.split(".")]
    if len(parts) > 2:
        return None
    table = parts[-1]
    if len(table) >= 2 and (
        (table[0] == table[-1] and table[0] in '`"')
        or (table[0] == "[" and table[-1] == "]")
    ):
        table = table[1:-1]
    return table.lower() if _VALID_IDENTIFIER_RE.fullmatch(table) else None


def _line_for_offset(source: str, first_line: int, offset: int) -> int:
    return first_line + source.count("\n", 0, offset)


def _mask_region(masked: list[str], source: str, start: int, end: int) -> None:
    for index in range(start, end):
        if source[index] != "\n":
            masked[index] = " "


def _quoted_region_end(source: str, start: int, closing: str) -> int:
    index = start + 1
    while index < len(source):
        if source[index] == closing:
            if index + 1 < len(source) and source[index + 1] == closing:
                index += 2
                continue
            return index + 1
        index += 1
    return len(source)


def _quoted_identifier_is_valid(source: str, start: int, end: int) -> bool:
    value = source[start + 1 : end - 1]
    return bool(_VALID_IDENTIFIER_RE.fullmatch(value))


def _mask_sql_values_and_comments(source: str) -> str:
    masked = list(source)
    previous_quote_end: int | None = None
    previous_table_quote = False
    index = 0
    while index < len(source):
        if source[index] == "'":
            index += 1
            while index < len(source):
                if source[index] == "'":
                    masked[index] = " "
                    index += 1
                    if index < len(source) and source[index] == "'":
                        masked[index] = " "
                        index += 1
                        continue
                    break
                if source[index] == "\\" and index + 1 < len(source):
                    masked[index] = " "
                    index += 1
                    if source[index] != "\n":
                        masked[index] = " "
                    index += 1
                    continue
                if source[index] != "\n":
                    masked[index] = " "
                index += 1
            continue
        if source[index] in '`"[':
            closing = "]" if source[index] == "[" else source[index]
            prefix = "".join(masked[max(0, index - 256) : index])
            quote_is_table = bool(_TABLE_QUOTE_PREFIX_RE.search(prefix))
            if (
                not quote_is_table
                and previous_quote_end is not None
                and previous_table_quote
            ):
                gap = "".join(masked[previous_quote_end:index])
                quote_is_table = bool(re.fullmatch(r"\s*\.\s*", gap))
            end = _quoted_region_end(source, index, closing)
            quote_is_table = quote_is_table and _quoted_identifier_is_valid(
                source, index, end
            )
            if not quote_is_table:
                _mask_region(masked, source, index, end)
            previous_quote_end = end
            previous_table_quote = quote_is_table
            index = end
            continue
        if source.startswith("--", index):
            while index < len(source) and source[index] != "\n":
                masked[index] = " "
                index += 1
            continue
        if source.startswith("/*", index):
            masked[index] = " "
            index += 1
            while index < len(source):
                if source.startswith("*/", index):
                    masked[index] = " "
                    index += 1
                    masked[index] = " "
                    index += 1
                    break
                if source[index] != "\n":
                    masked[index] = " "
                index += 1
            continue
        index += 1
    return "".join(masked)


def _skip_parenthesised(source: str, opening: int) -> int | None:
    depth = 1
    index = opening + 1
    while index < len(source):
        if source[index] == "(":
            depth += 1
        elif source[index] == ")":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return None


def _cte_names(source: str) -> set[str]:
    prefix = _WITH_PREFIX_RE.match(source)
    if prefix is None:
        return set()

    names: set[str] = set()
    index = prefix.end()
    while True:
        declaration = _CTE_DECLARATION_RE.match(source, index)
        if declaration is None:
            return names
        name = _normalise_table(declaration.group("name"))
        if name is not None:
            names.add(name)
        closing = _skip_parenthesised(source, declaration.end() - 1)
        if closing is None:
            return names
        index = closing
        while index < len(source) and source[index].isspace():
            index += 1
        if index >= len(source) or source[index] != ",":
            return names
        index += 1


def _extract_tables(source: str, first_line: int) -> set[tuple[int, str]]:
    searchable = _mask_sql_values_and_comments(source)
    if not _SQL_PREFIX_RE.match(searchable):
        return set()
    cte_names = _cte_names(searchable)
    matches = list(_TABLE_REFERENCE_RE.finditer(searchable))
    matches.extend(_UPDATE_REFERENCE_RE.finditer(searchable))
    matches.extend(_DDL_REFERENCE_RE.finditer(searchable))
    references: set[tuple[int, str]] = set()
    for match in matches:
        raw = match.group("table")
        adjacent = searchable[max(0, match.start("table") - 1) : match.end("table") + 2]
        if _DYNAMIC_MARKER in raw or _DYNAMIC_MARKER in adjacent:
            continue
        table = _normalise_table(raw)
        if table is None or table in cte_names:
            continue
        references.add(
            (_line_for_offset(source, first_line, match.start("table")), table)
        )
    return references


class _SqlStringVisitor(ast.NodeVisitor):
    def __init__(self, tree: ast.AST) -> None:
        self.docstrings = _docstring_nodes(tree)
        self.references: set[tuple[int, str]] = set()

    def _record(self, value: str, line: int) -> None:
        self.references.update(_extract_tables(value, line))

    def _static_string(self, node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._static_string(node.left)
            right = self._static_string(node.right)
            if left is not None and right is not None:
                return left + right
        return None

    def visit_Constant(self, node: ast.Constant) -> None:
        if node in self.docstrings or not isinstance(node.value, str):
            return
        self._record(node.value, node.lineno)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        if node in self.docstrings:
            return
        parts = [
            value.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str)
            else _DYNAMIC_MARKER
            for value in node.values
        ]
        self._record("".join(parts), node.lineno)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        value = self._static_string(node)
        if value is not None:
            self._record(value, node.lineno)


def validate_schema_refs(repo_root: Path) -> list[SchemaReferenceFinding]:
    """Return sorted unknown runtime table references for one repository root."""
    root = repo_root.resolve()
    app_root = root.joinpath(*APP_ROOT_PARTS)
    if not app_root.is_dir():
        raise SchemaReferenceError(f"backend app directory not found: {app_root}")

    parsed: list[tuple[Path, str, ast.AST]] = []
    for path in _runtime_python_files(app_root):
        source, tree = _parse_source(path)
        parsed.append((path, source, tree))

    known_tables = _declared_tables(parsed) | SQLITE_SYSTEM_TABLES
    findings: set[SchemaReferenceFinding] = set()
    for path, source, tree in parsed:
        visitor = _SqlStringVisitor(tree)
        visitor.visit(tree)
        relative_path = path.relative_to(root).as_posix()
        for line, table in visitor.references:
            if table not in known_tables:
                findings.add(SchemaReferenceFinding(relative_path, line, table))
    return sorted(findings)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument(
        "--json", action="store_true", help="emit machine-readable JSON"
    )
    args = parser.parse_args(argv)

    try:
        findings = validate_schema_refs(args.repo_root)
    except SchemaReferenceError as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {"findings": [asdict(finding) for finding in findings]}, sort_keys=True
            )
        )
    elif findings:
        print("FAIL: unknown runtime SQL table references")
        for finding in findings:
            print(f"{finding.file}:{finding.line}: unknown table '{finding.table}'")
    else:
        print("PASS: runtime SQL table references match SQLModel declarations")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
