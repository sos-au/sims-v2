"""Transform legacy physical-card history into current card records."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import date, datetime, timezone
from typing import Any

from sqlmodel import Session, col, select

from app.legacy_migration.context import MigrationContext
from app.legacy_migration.ledger import LedgerEntry
from app.legacy_migration.mappings import MappingBundle, MappingError
from app.legacy_migration.types import (
    Disposition,
    MigrationIssue,
    RunStatus,
    SourceRef,
    StageResult,
)
from app.models.id_card import (
    IdCard,
    IdCardEvent,
    IdCardEventSource,
    IdCardEventType,
    IdCardHandoverTo,
    IdCardStatus,
)
from app.models.qr_credential import QrCredential
from app.models.sangat import Sangat
from app.models.sevadar import Sevadar

_CARD_TABLE = "sevamgmt_sevadar_idcard"
_MAX_SOURCE_ROWS = 100_000
_MAX_TEXT = 255


def _rows(source: sqlite3.Connection, *, batch_size: int) -> Iterator[sqlite3.Row]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cursor = source.execute(f'SELECT * FROM "{_CARD_TABLE}" ORDER BY "id" ASC')
    count = 0
    while batch := cursor.fetchmany(batch_size):
        for row in batch:
            count += 1
            if count > _MAX_SOURCE_ROWS:
                raise MappingError(f"source scan exceeds {_MAX_SOURCE_ROWS} rows: {_CARD_TABLE}")
            yield row


def _archive(source_ref: SourceRef) -> str:
    return f"archive:{source_ref.source_table}:{source_ref.source_primary_key}"


def _record(
    context: MigrationContext,
    source_ref: SourceRef,
    disposition: Disposition,
    *,
    target: str | None = None,
    reason: str = "",
) -> None:
    if context.ledger is None:
        return
    context.ledger.add_entry(
        LedgerEntry(
            source_ref,
            disposition,
            target_ref=target,
            archive_ref=_archive(source_ref)
            if disposition in {Disposition.TRANSFORMED, Disposition.ARCHIVED_EXCEPTION}
            else None,
            reason=reason,
        )
    )


def _issue(context: MigrationContext, kind: str, source: SourceRef, summary: str) -> str:
    issue = MigrationIssue(kind, source, summary)
    context.add_issue(issue)
    return issue.issue_id


def _field_contract(bundle: MappingBundle, values: Mapping[str, Any]) -> None:
    try:
        fields = bundle.fields[_CARD_TABLE]
    except KeyError as error:
        raise MappingError(f"missing field contract: {_CARD_TABLE}") from error
    for column in values:
        mapping = fields.get(column)
        if mapping is None:
            raise MappingError(f"missing field contract: {_CARD_TABLE}.{column}")
        if mapping.action not in {"migrate", "transform", "archive", "security_retire"}:
            raise MappingError(f"unsupported field action: {_CARD_TABLE}.{column}")


def _source_datetime(value: Any, *, field: str) -> datetime:
    if value is None or str(value).strip() == "":
        raise MappingError(f"{field} is empty")
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as error:
            raise MappingError(f"{field} is not an ISO timestamp") from error
    return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)


def _source_date(value: Any, *, field: str, required: bool = False) -> date | None:
    if value is None or str(value).strip() == "":
        if required:
            raise MappingError(f"{field} is empty")
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        if "T" in text or " " in text:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        return date.fromisoformat(text)
    except ValueError as error:
        raise MappingError(f"{field} is not an ISO date") from error


def _distribution(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().casefold() in {"true", "1"}:
        return True
    if isinstance(value, str) and value.strip().casefold() in {"false", "0"}:
        return False
    raise MappingError("distribution_status is not a boolean")


def _handover(value: Any) -> IdCardHandoverTo | None:
    text = "" if value is None else str(value).strip().casefold()
    if not text:
        return None
    if text in {"self", "member", "sevadar", "me"}:
        return IdCardHandoverTo.SELF
    if text in {"other", "staff", "admin", "delegate", "proxy"}:
        return IdCardHandoverTo.OTHER
    raise MappingError("handed_to is not a reviewed handover value")


def _bounded(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text[:limit] if text else None


def _card_number_state(value: Any, *, occurrences: int = 1) -> str:
    if value is None or not str(value).strip():
        return "blank"
    return "repeated" if occurrences > 1 else "present"


def _card_number_reference(value: Any, source_id: Any) -> str:
    if value is None or not str(value).strip():
        return f"legacy-card:{source_id}:blank"
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
    return f"legacy-card:{source_id}:sha256:{digest}"


def _event_reason(
    row: Mapping[str, Any],
    *,
    source_id: Any,
    distribution: bool,
    issue_date: date | None,
    expiry_date: date | None,
    latest_expiry_date: date | None,
    card_number_state: str,
    order: int,
) -> str:
    payload = {
        "source": f"{_CARD_TABLE}:{source_id}",
        "source_card_number": _card_number_reference(row.get("card_number"), source_id),
        "card_number_state": card_number_state,
        "distribution_status": distribution,
        "issue_date": issue_date.isoformat() if issue_date else None,
        "expiry_date": expiry_date.isoformat() if expiry_date else None,
        "history_latest_expiry_date": latest_expiry_date.isoformat()
        if latest_expiry_date
        else None,
        "history_order": order,
        "transformation": "legacy_physical_card_history",
        "chronology_exception": row.get("_chronology_exception"),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))[:500]


def _ordered_group(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    prepared: list[tuple[tuple[datetime, datetime, int], dict[str, Any]]] = []
    errors: list[str] = []
    for row in rows:
        try:
            created = _source_datetime(row.get("created_dttm"), field="created_dttm")
            updated = _source_datetime(row.get("updated_dttm"), field="updated_dttm")
            issue = _source_date(row.get("issue_date"), field="issue_date")
            expiry = _source_date(row.get("expiry_date"), field="expiry_date")
            row["_created_at"] = created
            row["_updated_at"] = updated
            row["_issue_date"] = issue
            row["_expiry_date"] = expiry
            row["_distribution"] = _distribution(row.get("distribution_status"))
            row["_handover"] = _handover(row.get("handed_to"))
            sort_time = (
                datetime.combine(issue, datetime.min.time(), tzinfo=timezone.utc)
                if issue
                else created
            )
            prepared.append(((sort_time, updated, int(row["id"])), row))
            if expiry is not None and expiry < (issue or sort_time.date()):
                row["_chronology_exception"] = "expiry_precedes_issue"
        except (MappingError, TypeError, ValueError) as error:
            errors.append(f"row {row.get('id')}: {error}")
    prepared.sort(key=lambda item: item[0])
    ordered = [row for _, row in prepared]
    if any(row.get("_distribution") and row.get("_handover") is None for row in ordered):
        errors.append("distributed row has no reviewed handover target")
    if any(
        row.get("_distribution")
        and row.get("_handover") is IdCardHandoverTo.OTHER
        and not str(row.get("handover_details") or "").strip()
        for row in ordered
    ):
        errors.append("distributed OTHER handover has no details")
    return ordered, errors


def _group_rows(source: sqlite3.Connection, *, batch_size: int) -> dict[Any, list[dict[str, Any]]]:
    groups: dict[Any, list[dict[str, Any]]] = {}
    for source_row in _rows(source, batch_size=batch_size):
        values = dict(source_row)
        groups.setdefault(values.get("sevadar_id"), []).append(values)
    return groups


def _source_ref(row: Mapping[str, Any]) -> SourceRef:
    values = {key: value for key, value in row.items() if not key.startswith("_")}
    return SourceRef.from_row(_CARD_TABLE, row["id"], values)


def _quarantine_group(
    context: MigrationContext,
    rows: list[dict[str, Any]],
    kind: str,
    summary: str,
    issue_ids: list[str],
) -> int:
    for row in rows:
        ref = _source_ref(row)
        issue_ids.append(_issue(context, kind, ref, summary))
        _record(context, ref, Disposition.QUARANTINED, reason=summary)
    return len(rows)


def _create_initial_cards(context: MigrationContext, session: Session, *, batch_size: int) -> None:
    """Give every imported sevadar still without a card row a DRAFT card."""
    has_card = select(IdCard.id).where(IdCard.sevadar_id == Sevadar.id).exists()
    code_taken = (
        select(IdCard.id)
        .where(IdCard.centre_id == Sangat.centre_id, IdCard.card_code == Sevadar.card_id)
        .exists()
    )
    after_id = ""
    while True:
        rows = session.exec(
            select(Sevadar, Sangat.centre_id)
            .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
            .where(
                col(Sevadar.id) > after_id,
                col(Sevadar.card_id).is_not(None),
                ~has_card,
                ~code_taken,
            )
            .order_by(col(Sevadar.id))
            .limit(batch_size)
        ).all()
        if not rows:
            return
        for sevadar, centre_id in rows:
            _add_initial_card(context, session, sevadar, centre_id)
        session.flush()
        after_id = rows[-1][0].id


def _add_initial_card(
    context: MigrationContext, session: Session, sevadar: Sevadar, centre_id: str
) -> None:
    source_id = sevadar.simsv1_sevadar_id
    if source_id is None or sevadar.card_id is None:
        raise MappingError("imported sevadar has no source identity or card ID")
    qr = session.get(QrCredential, str(context.target_id("qr_credential", source_id)))
    usable = qr is not None and qr.sevadar_id == sevadar.id and qr.centre_id == centre_id
    card_id = str(context.target_id("id_card_initial", source_id))
    card = IdCard(
        id=card_id,
        centre_id=centre_id,
        sevadar_id=sevadar.id,
        card_code=sevadar.card_id,
        status=IdCardStatus.DRAFT,
        issued_at=sevadar.created_at,
        qr_credential_id=qr.id if usable and qr is not None else None,
        active_key=sevadar.id,
        created_at=sevadar.created_at,
        updated_at=sevadar.created_at,
    )
    session.add(card)
    session.flush()
    session.add(
        IdCardEvent(
            id=str(context.target_id("id_card_initial_event", source_id)),
            id_card_id=card_id,
            centre_id=centre_id,
            event_type=IdCardEventType.ISSUED,
            source=IdCardEventSource.MIGRATION,
            occurred_at=sevadar.created_at,
            created_at=sevadar.created_at,
            updated_at=sevadar.created_at,
        )
    )


def migrate_cards(
    context: MigrationContext,
    source: sqlite3.Connection,
    decisions: tuple[Mapping[str, Any], ...] = (),
    *,
    batch_size: int = 256,
) -> StageResult:
    """Create one current card per source sevadar and one event per source row.

    Imported sevadars with no print record get a DRAFT card, as every profile does.
    """
    del decisions
    session: Session = context.target_session
    issue_ids: list[str] = []
    processed = 0
    try:
        bundle = context.mapping_bundle or MappingBundle.load(source_connection=source)
        groups = _group_rows(source, batch_size=batch_size)
        card_number_occurrences: dict[str, int] = {}
        for rows in groups.values():
            for row in rows:
                value = row.get("card_number")
                if value is not None and str(value).strip():
                    key = str(value)
                    card_number_occurrences[key] = card_number_occurrences.get(key, 0) + 1
        session.rollback()
        with session.begin():
            for sevadar_source_id, source_rows in groups.items():
                for row in source_rows:
                    _field_contract(bundle, row)
                ordered, errors = _ordered_group(source_rows)
                if errors:
                    processed += _quarantine_group(
                        context,
                        source_rows,
                        "CARD_HISTORY_CONTRADICTION",
                        "; ".join(errors)[:500],
                        issue_ids,
                    )
                    continue
                if sevadar_source_id is None or isinstance(sevadar_source_id, bool):
                    processed += _quarantine_group(
                        context,
                        source_rows,
                        "CARD_SEVADAR_DEPENDENCY",
                        "card row has no valid source sevadar reference",
                        issue_ids,
                    )
                    continue
                target_sevadar_id = str(context.target_id("sevamgmt_sevadar", sevadar_source_id))
                sevadar = session.get(Sevadar, target_sevadar_id)
                if sevadar is None:
                    processed += _quarantine_group(
                        context,
                        source_rows,
                        "CARD_SEVADAR_DEPENDENCY",
                        "source sevadar was not imported",
                        issue_ids,
                    )
                    continue
                sangat = session.get(Sangat, sevadar.sangat_id)
                qr_id = str(context.target_id("qr_credential", sevadar_source_id))
                qr = session.get(QrCredential, qr_id)
                if (
                    sangat is None
                    or qr is None
                    or qr.sevadar_id != target_sevadar_id
                    or qr.centre_id != sangat.centre_id
                ):
                    processed += _quarantine_group(
                        context,
                        source_rows,
                        "CARD_QR_DEPENDENCY",
                        "imported sevadar or legacy QR credential is unresolved",
                        issue_ids,
                    )
                    continue
                card_code = sevadar.simsv1_card_id
                if not card_code:
                    processed += _quarantine_group(
                        context,
                        source_rows,
                        "CARD_IDENTIFIER_MISSING",
                        "imported sevadar has no preserved SIMS v1 card identifier",
                        issue_ids,
                    )
                    continue
                duplicate = session.exec(
                    select(IdCard).where(
                        IdCard.centre_id == sangat.centre_id,
                        IdCard.card_code == card_code,
                    )
                ).first()
                card_id = str(context.target_id("id_card", sevadar_source_id))
                if duplicate is not None and duplicate.id != card_id:
                    processed += _quarantine_group(
                        context,
                        source_rows,
                        "CARD_TARGET_UNIQUENESS",
                        "preserved card identifier conflicts in the target centre",
                        issue_ids,
                    )
                    continue
                earliest = ordered[0]
                latest = ordered[-1]
                latest_expiry_date = max(
                    (row["_expiry_date"] for row in ordered if row["_expiry_date"] is not None),
                    default=None,
                )
                latest_handover = (
                    next(
                        (row for row in reversed(ordered) if row.get("_handover") is not None),
                        None,
                    )
                    if latest["_distribution"]
                    else None
                )
                card = IdCard(
                    id=card_id,
                    centre_id=sangat.centre_id,
                    sevadar_id=target_sevadar_id,
                    card_code=str(card_code),
                    status=IdCardStatus.ACTIVE if latest["_distribution"] else IdCardStatus.PRINTED,
                    issued_at=earliest["_created_at"]
                    if earliest["_issue_date"] is None
                    else datetime.combine(
                        earliest["_issue_date"], datetime.min.time(), tzinfo=timezone.utc
                    ),
                    qr_credential_id=qr_id,
                    handed_over_at=(
                        latest_handover["_created_at"]
                        if latest_handover is not None and latest_handover["_issue_date"] is None
                        else datetime.combine(
                            latest_handover["_issue_date"], datetime.min.time(), tzinfo=timezone.utc
                        )
                        if latest_handover is not None
                        else None
                    ),
                    handed_to=latest_handover.get("_handover") if latest_handover else None,
                    handover_details=_bounded(latest_handover.get("handover_details"), _MAX_TEXT)
                    if latest_handover
                    else None,
                    comments=_bounded(latest.get("comments"), 2000),
                    active_key=target_sevadar_id,
                    created_by=_bounded(earliest.get("created_by"), 36),
                    created_at=earliest["_created_at"],
                    updated_by=_bounded(latest.get("updated_by"), 36),
                    updated_at=latest["_updated_at"],
                )
                session.add(card)
                session.flush()
                for order, row in enumerate(ordered, start=1):
                    ref = _source_ref(row)
                    event_id = str(context.target_id(_CARD_TABLE, row["id"]))
                    event = IdCardEvent(
                        id=event_id,
                        id_card_id=card_id,
                        centre_id=sangat.centre_id,
                        event_type=IdCardEventType.HANDED_OVER
                        if row["_distribution"]
                        else IdCardEventType.MARKED_PRINTED,
                        source=IdCardEventSource.MIGRATION,
                        reason=_event_reason(
                            row,
                            source_id=row["id"],
                            distribution=row["_distribution"],
                            issue_date=row["_issue_date"],
                            expiry_date=row["_expiry_date"],
                            latest_expiry_date=latest_expiry_date,
                            card_number_state=_card_number_state(
                                row.get("card_number"),
                                occurrences=card_number_occurrences.get(
                                    str(row.get("card_number")), 1
                                ),
                            ),
                            order=order,
                        ),
                        occurred_at=(
                            datetime.combine(
                                row["_issue_date"], datetime.min.time(), tzinfo=timezone.utc
                            )
                            if row["_issue_date"] is not None
                            else row["_created_at"]
                        ),
                        evidence_ref=_card_number_reference(row.get("card_number"), row["id"]),
                        created_by=_bounded(row.get("created_by"), 36),
                        created_at=row["_created_at"],
                        updated_by=_bounded(row.get("updated_by"), 36),
                        updated_at=row["_updated_at"],
                    )
                    session.add(event)
                    card_number_state = _card_number_state(
                        row.get("card_number"),
                        occurrences=card_number_occurrences.get(str(row.get("card_number")), 1),
                    )
                    card_number_reference = _card_number_reference(
                        row.get("card_number"), row["id"]
                    )
                    _record(
                        context,
                        ref,
                        Disposition.TRANSFORMED,
                        target=event_id,
                        reason=(
                            "physical card row transformed to id_card_event; "
                            f"card_number_state={card_number_state}; "
                            f"source_card_number={card_number_reference}"
                        ),
                    )
                    processed += 1
            _create_initial_cards(context, session, batch_size=batch_size)
        return StageResult(
            "cards",
            RunStatus.BLOCKED if issue_ids else RunStatus.SUCCEEDED,
            processed,
            tuple(issue_ids),
        )
    except Exception as error:
        session.rollback()
        return StageResult("cards", RunStatus.FAILED, processed, tuple(issue_ids), str(error))


run_cards_stage = migrate_cards
migrate_card_history = migrate_cards

__all__ = ["migrate_cards", "migrate_card_history", "run_cards_stage"]
