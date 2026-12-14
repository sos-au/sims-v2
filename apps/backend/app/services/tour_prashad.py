"""Prashad is explicit registration, not a side effect of assigning an area or scanning for seva."""

import secrets
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.sangat import Sangat
from app.models.seva_area import Event
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar
from app.models.tour_allocation import TourHost
from app.models.tour_prashad import (
    Attendee,
    PrashadArea,
    PrashadRegistration,
    PrashadReport,
    PrashadSession,
    PrashadSevadar,
    RegistrationAction,
    RegistrationRequest,
)
from app.services import audit_service, seva_demand
from app.services import tour_allocation as plans
from app.services.auth import EffectiveAccess
from app.services.qr_credentials import resolve_qr_credential


def audit(
    db: Session,
    event: Event,
    actor: str,
    record: PrashadRegistration | PrashadSession | PrashadReport,
    action: str,
) -> None:
    audit_service.record_registered(
        db,
        action="tour_prashad.change",
        entity_type=record.__tablename__,
        entity_id=record.id,
        actor_id=actor,
        centre_id=event.centre_id,
        field=action,
        subject_version=getattr(record, "version", 1),
    )


def session_for(db: Session, event: Event, session_id: str) -> PrashadSession:
    row = db.get(PrashadSession, session_id)
    if not row or row.event_id != event.id:
        raise HTTPException(404, "Prashad event not found for this tour.")
    return row


def area_map(db: Session, event: Event) -> tuple[dict[str, PrashadArea], dict[str, set[str]]]:
    # Use permanent area IDs, not demand IDs: replacing a capacity target must
    # not undo an exclusion. A parent exclusion also covers new sub-areas.
    demands = db.exec(
        select(SevaDemand).where(
            SevaDemand.event_id == event.id, col(SevaDemand.deleted_at).is_(None)
        )
    ).all()
    cache = seva_demand._load_area_cache(db, {d.seva_area_id for d in demands})
    areas: dict[str, PrashadArea] = {}
    targets: dict[str, set[str]] = {}
    for d in demands:
        path = seva_demand.to_read(db, d, event.centre_id, cache)
        leaf = d.seva_area_id
        parent = path.area_id if path.area_id != leaf else None
        targets[d.id] = {leaf}
        if parent:
            areas[parent] = PrashadArea(id=parent, name=cache[parent].name)
            targets[d.id].add(parent)
        areas[leaf] = PrashadArea(id=leaf, name=cache[leaf].name, parent_id=parent)
    return areas, targets


def validate_exclusions(
    db: Session, event: Event, ids: list[str], previous: list[str]
) -> list[str]:
    if ids and set(ids) - set(previous) - area_map(db, event)[0].keys():
        raise HTTPException(422, "Choose seva areas from this tour.")
    return sorted(set(ids))


def candidates(
    db: Session, host: TourHost, event: Event, access: EffectiveAccess, session: PrashadSession
) -> dict[str, Attendee]:
    plan = plans.workspace(db, host, event.id, access=access)
    active_targets = {t.id for t in plan.targets}
    if session.excluded_area_ids:
        _, targets = area_map(db, event)
        active_targets.intersection_update(
            key for key, ids in targets.items() if ids.isdisjoint(session.excluded_area_ids)
        )
    people: dict[str, Attendee] = {}
    for a in plan.assignments:
        if not a.eligible or a.target_id not in active_targets:
            continue
        # Never merge by name or mobile. A visitor may not have a local SIMS profile.
        key = f"s:{a.sevadar_id}" if a.sevadar_id else f"e:{a.submission_id}"
        person = people.setdefault(
            key,
            Attendee(key=key, name=a.display_name, areas=[], source_centre=a.source_centre_name),
        )
        person._submission_keys.add(f"e:{a.submission_id}")
        area = a.sub_area_name or a.target_label
        if area not in person.areas:
            person.areas.append(area)
    return people


def registrations(db: Session, session: PrashadSession) -> dict[str, PrashadRegistration]:
    return {
        r.person_key: r
        for r in db.exec(
            select(PrashadRegistration).where(PrashadRegistration.session_id == session.id)
        )
    }


def find_sevadars(
    db: Session,
    access: EffectiveAccess,
    saved: dict[str, PrashadRegistration],
    *,
    query: str | None = None,
    ids: set[str] | None = None,
) -> list[PrashadSevadar]:
    """Use the same directory scope for suggestions and submitted identities."""
    name = col(Sangat.first_name) + " " + col(Sangat.last_name)
    stmt = (
        sa_select(col(Sevadar.id), col(Sevadar.simsv1_sevadar_id), name, col(Centre.name))
        .select_from(Sevadar)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .join(Centre, col(Centre.id) == col(Sangat.centre_id))
        .where(col(Centre.is_active).is_(True))
    )
    if "sevadar.read" not in access.national_permissions:
        allowed = [c for c in access.centre_ids if "sevadar.read" in access.permissions_for(c)]
        if not allowed:
            raise HTTPException(403, "Sevadar directory access is required.")
        stmt = stmt.where(col(Centre.id).in_(allowed))
    if ids is not None:
        stmt = stmt.where(col(Sevadar.id).in_(ids))
    else:
        term = " ".join((query or "").split()).removeprefix("#").strip()
        if term.isascii() and term.isdigit():
            if len(term) > 10 or int(term) > 2147483647:
                return []
            stmt = stmt.where(col(Sevadar.simsv1_sevadar_id) == int(term))
        elif len(term) >= 2:
            stmt = stmt.where(name.icontains(term, autoescape=True) | (col(Sevadar.id) == term))
        else:
            return []
        stmt = stmt.order_by(name, col(Centre.name), col(Sevadar.id)).limit(20)
    sponsors = {r.sponsor_key for r in saved.values() if r.sponsor_key}
    results = []
    for sid, number, full_name, centre in db.execute(stmt):
        key = "s:" + sid
        row = saved.get(key)
        reason = None
        if row and row.sponsor_key:
            reason = "Already linked to a family"
        elif key in sponsors:
            reason = "Already has family members"
        results.append(
            PrashadSevadar(
                sevadar_id=sid,
                number=number,
                name=full_name.strip(),
                centre=centre,
                registered=row is not None,
                blocked_reason=reason,
            )
        )
    return results


def needs_review(
    record: PrashadRegistration, people: dict[str, Attendee], saved: dict[str, PrashadRegistration]
) -> bool:
    if record.person_key in people:
        return False
    if record.sponsor_key:
        return record.sponsor_key not in people or record.sponsor_key not in saved
    return True


def roster(people: dict[str, Attendee], saved: dict[str, PrashadRegistration]) -> list[Attendee]:
    result = dict(people)
    for key, record in saved.items():
        base = people.get(key) or Attendee(
            key=key,
            name=record.name,
            areas=[],
        )
        result[key] = base.model_copy(
            update=dict(
                registration_id=record.id,
                sponsor=record.sponsor_key,
                relationship=record.relationship,
                version=record.version,
                checked_in_at=record.checked_in_at,
                received_at=record.received_at,
                review=needs_review(record, people, saved),
            )
        )
    return sorted(result.values(), key=lambda p: (p.name.casefold(), p.key))


def new_pass() -> str:
    return "PR-" + secrets.token_urlsafe(24)


def confirm_sevadar(db: Session, event: Event, actor: str, record: PrashadRegistration) -> None:
    record.sponsor_key = None
    record.relationship = None
    record.version += 1
    record.updated_by = actor
    record.updated_at = utc_now()
    audit(db, event, actor, record, "confirm_sevadar")


def register(
    db: Session,
    event: Event,
    session: PrashadSession,
    access: EffectiveAccess,
    actor: str,
    body: RegistrationRequest,
    people: dict[str, Attendee],
) -> None:
    if body.sponsor not in people:
        raise HTTPException(409, "Select a currently eligible allocated sevadar.")
    adding_family = bool(body.guests or body.sevadars)
    if session.mode == "sevadars_only" and adding_family:
        raise HTTPException(422, "This event is for sevadars only.")
    saved = registrations(db, session)
    if adding_family and body.sponsor in saved and saved[body.sponsor].sponsor_key:
        raise HTTPException(409, "Unlink this sevadar before adding their own family.")
    selected = [people[body.sponsor]]
    if body.sevadars:
        requested = {link.sevadar_id for link in body.sevadars}
        matches = {m.sevadar_id: m for m in find_sevadars(db, access, saved, ids=requested)}
        for link in body.sevadars:
            match = matches.get(link.sevadar_id)
            if not match:
                raise HTTPException(422, "Choose a sevadar from the search results.")
            key = "s:" + link.sevadar_id
            if any(p.key == key for p in selected):
                raise HTTPException(409, "Select each person only once.")
            existing = saved.get(key)
            if match.blocked_reason and not (existing and existing.sponsor_key == body.sponsor):
                raise HTTPException(409, match.blocked_reason)
            if existing and needs_review(existing, people, saved):
                raise HTTPException(409, "Review the existing registration before linking.")
            if any(
                r.sponsor_key == body.sponsor
                and r.person_key.startswith("g:")
                and r.name.casefold() == match.name.casefold()
                for r in saved.values()
            ):
                raise HTTPException(409, "Check the event-only family member with this name first.")
            base = people.get(key) or Attendee(key=key, name=match.name, areas=[])
            selected.append(
                base.model_copy(update={"sponsor": body.sponsor, "relationship": link.relationship})
            )
    for guest in body.guests:
        if any(
            r.sponsor_key == body.sponsor and r.name.casefold() == guest.name.casefold()
            for r in saved.values()
        ) or any(p.name.casefold() == guest.name.casefold() for p in selected):
            raise HTTPException(
                409, "This family member may already be registered. Check the family list."
            )
        selected.append(
            Attendee(
                key=f"g:{new_uuid()}",
                name=guest.name,
                areas=[],
                sponsor=body.sponsor,
                relationship=guest.relationship,
            )
        )
    # A visitor may have gained a SIMS match or a Sangat member may have
    # become a sevadar since receiving a pass. Never issue a second one.
    ids = {p.key[2:] for p in selected if p.key.startswith("s:")}
    if ids and any(key.startswith("p:") for key in saved):
        profiles = db.exec(select(Sevadar).where(col(Sevadar.id).in_(ids)))
        if any(f"p:{s.sangat_id}" in saved for s in profiles):
            raise HTTPException(409, "Review the existing family registration first.")
    for person in selected:
        if person.key.startswith("s:") and not person._submission_keys.isdisjoint(saved):
            raise HTTPException(
                409, "Review the original visitor registration before registering again."
            )
        previous = saved.get(person.key)
        if previous:
            if person.sponsor and not previous.sponsor_key:
                previous.sponsor_key = person.sponsor
                previous.relationship = person.relationship
                previous.version += 1
                previous.updated_by = actor
                previous.updated_at = utc_now()
                audit(db, event, actor, previous, "link_family")
            continue
        record = PrashadRegistration(
            session_id=session.id,
            person_key=person.key,
            name=person.name,
            relationship=person.relationship,
            sponsor_key=person.sponsor,
            pass_code=new_pass(),
            created_by=actor,
            updated_by=actor,
        )
        db.add(record)
        audit(db, event, actor, record, "register")


def change(
    db: Session,
    event: Event,
    actor: str,
    body: RegistrationAction,
    people: dict[str, Attendee],
    saved: dict[str, PrashadRegistration],
) -> None:
    row = next((r for r in saved.values() if r.id == body.registration_id), None)
    if not row:
        raise HTTPException(404, "Registration not found.")
    action = body.action
    if row.version != body.version:
        raise HTTPException(409, "This registration changed. Refresh and check its status.")
    if action in ("check_in", "distribute", "reissue") and needs_review(row, people, saved):
        raise HTTPException(409, "Review the sevadar’s allocation before continuing.")
    now = utc_now()
    if action == "unlink":
        if not row.sponsor_key or row.person_key not in people:
            raise HTTPException(409, "Only independently eligible sevadars can be unlinked.")
        confirm_sevadar(db, event, actor, row)
        return
    if action == "cancel":
        dependants = [r for r in saved.values() if r.sponsor_key == row.person_key]
        if row.checked_in_at or any(r.person_key not in people for r in dependants):
            raise HTTPException(
                409, "Undo check-in and remove dependent family registrations first."
            )
        for r in dependants:
            confirm_sevadar(db, event, actor, r)
        db.delete(row)
    elif action == "reissue":
        row.pass_code = new_pass()
    elif action == "check_in":
        if row.checked_in_at:
            raise HTTPException(409, "Already checked in.")
        row.checked_in_at = now
    elif action == "distribute":
        if row.received_at:
            raise HTTPException(409, "Prashad already received.")
        if not row.checked_in_at:
            raise HTTPException(409, "Check in this person first.")
        row.received_at = now
    elif action == "undo_check_in":
        if row.received_at or not row.checked_in_at:
            raise HTTPException(409, "Only checked-in people awaiting Prashad can be checked out.")
        row.checked_in_at = None
    elif action == "undo_distribution":
        if not row.received_at:
            raise HTTPException(409, "No distribution to reverse.")
        row.received_at = None
    row.updated_by = actor
    row.updated_at = now
    row.version += 1
    audit(db, event, actor, row, action)


def resolve_scan(
    db: Session, event: Event, code: str, saved: dict[str, PrashadRegistration]
) -> str:
    if code.startswith("PR-"):
        for row in saved.values():
            if row.pass_code == code:
                return row.id
    else:
        try:
            url = urlsplit(code)
            token = parse_qs(url.query).get("token", [""])[0] if url.path == "/check-in" else code
        except ValueError:
            token = ""
        if token and len(token) <= 64:
            credential = resolve_qr_credential(db, token=token, centre_id=event.centre_id)
            if credential and (record := saved.get("s:" + credential.sevadar_id)):
                return record.id
    raise HTTPException(404, "No active registration for this pass at this Prashad event.")
