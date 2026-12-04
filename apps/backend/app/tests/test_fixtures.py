"""Tests for deterministic development fixtures and safety guards."""

from __future__ import annotations

import json

import pytest
from sqlmodel import Session, select

from app import fixtures
from app.cli import main
from app.fixtures import (
    FIXTURE_MARKER,
    fixture_id,
    sangat_fixture_id,
    seed_demo_data,
    seed_reference_data,
)
from app.models.centre import Centre, CentreHierarchyRole
from app.models.dev_fixture import DevFixtureMarker
from app.models.family import Family, FamilySangat
from app.models.legacy_configuration import LegacyConfigurationCode
from app.models.role_enum import Role
from app.models.rotation import ProposalAction, RotationCycle, RotationProposal
from app.models.sangat import GenderEnum, Sangat, SangatAddress
from app.models.seva import Seva
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import CertificateType, Language, Sevadar, SevadarLanguage
from app.models.sevadar_document import SevadarDocumentType
from app.models.suburb import Suburb
from app.models.user import IdentityAccount, LocalCredential, User, UserCentreRole
from app.models.user import Role as RoleModel
from app.models.waitlist import WaitlistContactAttempt, WaitlistEntry, WaitlistType

pytestmark = pytest.mark.unit

EXPECTED_LANGUAGE_CODES = frozenset(
    {
        "english",
        "hindi",
        "punjabi",
        "gujarati",
        "sindhi",
        "marathi",
        "urdu",
        "tagalog",
        "nepali",
        "tamil",
        "bengali",
        "telugu",
        "sanskrit",
        "haryanvi",
        "dogri",
        "odia",
        "german",
        "spanish",
        "malay",
        "indonesian",
        "japanese",
        "french",
        "korean",
        "greek",
        "macedonian",
        "cebuano",
        "bhojpuri",
        "swahili",
        "arabic",
        "chinese",
        "italian",
        "polish",
        "marwari",
        "zulu",
        "pahari",
        "czech",
        "dutch",
        "finnish",
        "kannada",
        "malayalam",
        "russian",
        "slovak",
        "turkish",
    }
)

EXPECTED_LANGUAGE_NAMES = frozenset(
    {
        "English",
        "Hindi",
        "Punjabi",
        "Gujarati",
        "Sindhi",
        "Marathi",
        "Urdu",
        "Tagalog",
        "Nepali",
        "Tamil",
        "Bengali",
        "Telugu",
        "Sanskrit",
        "Haryanvi",
        "Dogri",
        "Odia",
        "German",
        "Spanish",
        "Malay",
        "Indonesian",
        "Japanese",
        "French",
        "Korean",
        "Greek",
        "Macedonian",
        "Cebuano",
        "Bhojpuri",
        "Swahili",
        "Arabic",
        "Chinese",
        "Italian",
        "Polish",
        "Marwari",
        "Zulu",
        "Pahari",
        "Czech",
        "Dutch",
        "Finnish",
        "Kannada",
        "Malayalam",
        "Russian",
        "Slovak",
        "Turkish",
    }
)


def test_reference_seed_uses_canonical_language_codes(session: Session):
    first = seed_reference_data(session)
    second = seed_reference_data(session)

    rows = session.exec(select(Language).order_by(Language.code)).all()

    assert first == second == {"centres": 6, "languages": 43, "suburbs": 34}
    assert len(rows) == 43
    assert {row.code for row in rows} == EXPECTED_LANGUAGE_CODES
    assert {row.name for row in rows} == EXPECTED_LANGUAGE_NAMES
    assert {row.code: row.name for row in rows if row.code in {"english", "hindi", "punjabi"}} == {
        "english": "English",
        "hindi": "Hindi",
        "punjabi": "Punjabi",
    }
    assert [(row.code, row.name) for row in rows[:3]] == [
        ("arabic", "Arabic"),
        ("bengali", "Bengali"),
        ("bhojpuri", "Bhojpuri"),
    ]


def test_reference_seed_populates_the_suburb_catalogue(session: Session):
    """The suburb dropdown is required to save a new family, so a seeded
    environment must offer suburbs for every state its centres sit in."""
    fixture = json.loads(
        (fixtures.FIXTURE_ROOT / "reference" / "suburbs.json").read_text(encoding="utf-8")
    )
    expected = {(row["name"], row["state"]) for row in fixture["suburbs"]}

    first = seed_reference_data(session)
    second = seed_reference_data(session)

    rows = session.exec(select(Suburb).order_by(Suburb.state, Suburb.name)).all()
    seeded = {(row.name, row.state.value) for row in rows}

    assert first["suburbs"] == second["suburbs"] == len(fixture["suburbs"])
    assert expected <= seeded
    centre_states = {centre.state.value for centre in session.exec(select(Centre)).all()}
    assert centre_states <= {state for _, state in expected}
    assert all(
        len(row["postcode"]) == 4 and row["postcode"].isdigit() for row in fixture["suburbs"]
    )
    # Reseeding must reconcile onto existing rows rather than duplicate them;
    # the table carries no unique constraint to catch it.
    assert len(seeded) == len(rows)


def test_reference_seed_reconciles_legacy_language_rows(session: Session):
    seed_reference_data(session)
    centre = session.exec(select(Centre).where(Centre.code == "MEL")).one()
    sangat = Sangat(
        id=fixture_id("test-sangat", "legacy-language"),
        centre_id=centre.id,
        first_name="Legacy",
        last_name="Kaur",
    )
    sevadar = Sevadar(
        id=fixture_id("test-sevadar", "legacy-language"),
        sangat_id=sangat.id,
    )
    session.add(sangat)
    session.add(sevadar)

    language = session.exec(select(Language).where(Language.code == "english")).one()
    language.code = "ENG"
    link = SevadarLanguage(
        id=fixture_id("test-sevadar-language", "legacy-language"),
        sevadar_id=sevadar.id,
        language_id=language.id,
    )
    session.add(link)
    session.commit()

    seed_reference_data(session)

    rows = session.exec(select(Language)).all()
    assert len(rows) == 43
    assert {row.code for row in rows} == EXPECTED_LANGUAGE_CODES
    assert session.get(Language, language.id).code == "english"
    assert session.get(SevadarLanguage, link.id).language_id == language.id


def test_reference_seed_is_idempotent(session: Session):
    first = seed_reference_data(session)
    second = seed_reference_data(session)

    centres = session.exec(select(Centre).order_by(Centre.code)).all()
    assert first == second == {"centres": 6, "languages": 43, "suburbs": 34}
    assert [centre.code for centre in centres] == ["ADL", "DRW", "HBA", "LST", "MEL", "SYD"]
    assert [centre.id for centre in centres] == [
        fixture_id("centre", "adelaide"),
        fixture_id("centre", "darwin-satellite"),
        fixture_id("centre", "hobart-satellite"),
        fixture_id("centre", "launceston-satellite"),
        fixture_id("centre", "melbourne"),
        fixture_id("centre", "sydney"),
    ]


def test_demo_seed_is_idempotent_and_marked(session: Session):
    first = seed_demo_data(session)
    credential_snapshot = [
        (row.user_id, row.password_hash, row.password_salt, row.password_changed_at)
        for row in session.exec(select(LocalCredential).order_by(LocalCredential.user_id)).all()
    ]
    identity_snapshot = [
        (row.user_id, row.provider, row.issuer, row.subject, row.verified_at)
        for row in session.exec(select(IdentityAccount).order_by(IdentityAccount.user_id)).all()
    ]
    second = seed_demo_data(session)

    users = [user for user in session.exec(select(User)).all() if user.username.startswith("demo.")]
    user_ids = {user.id for user in users}
    assignments = [
        assignment
        for assignment in session.exec(select(UserCentreRole)).all()
        if assignment.user_id in user_ids
    ]
    marker = session.exec(
        select(DevFixtureMarker).where(DevFixtureMarker.marker == FIXTURE_MARKER)
    ).one()

    expected = fixtures.demo_expected_counts()
    assert first == second == expected
    assert len(users) == 2
    assert len(assignments) == expected["demo_user_roles"]
    assert len(session.exec(select(IdentityAccount)).all()) == expected["identity_accounts"]
    assert len(session.exec(select(LocalCredential)).all()) == expected["local_credentials"]
    assert credential_snapshot == [
        (row.user_id, row.password_hash, row.password_salt, row.password_changed_at)
        for row in session.exec(select(LocalCredential).order_by(LocalCredential.user_id)).all()
    ]
    assert identity_snapshot == [
        (row.user_id, row.provider, row.issuer, row.subject, row.verified_at)
        for row in session.exec(select(IdentityAccount).order_by(IdentityAccount.user_id)).all()
    ]
    assert marker.seed_version == fixtures.FIXTURE_SEED_VERSION
    assert all(user.email and user.email.endswith(".invalid") for user in users)

    roles = set()
    coordinator_centres = set()
    for assignment in assignments:
        role = session.get(RoleModel, assignment.role_id)
        assert role is not None
        roles.add(role.name)
        if role.name == Role.COORDINATOR.value:
            coordinator_centres.add(assignment.centre_id)
    assert roles == {Role.NATIONAL_ADMIN.value, Role.COORDINATOR.value}
    assert coordinator_centres == {
        fixture_id("centre", "hobart-satellite"),
        fixture_id("centre", "launceston-satellite"),
        fixture_id("centre", "melbourne"),
    }


def test_demo_seed_derives_card_id_from_centre_state(session: Session):
    seed_demo_data(session)
    sevadar = session.exec(
        select(Sevadar).where(Sevadar.sangat_id == sangat_fixture_id("synthetic-02"))
    ).one()

    assert sevadar.simsv1_sevadar_id == 9102
    assert sevadar.card_id == "39102"


def test_additional_profiles_reject_removed_year_field():
    payload = fixtures._read_fixture(fixtures.SYNTHETIC_PROFILES_FIXTURE)
    payload["sevadars"][0]["year_initiated"] = 2020

    with pytest.raises(ValueError, match="unexpected fields"):
        fixtures._validate_synthetic_profile_payload(payload)


def test_demo_seed_reuses_legacy_family_link(session: Session):
    seed_reference_data(session)
    sangat_ids = [sangat_fixture_id("mel-bedi-mira"), sangat_fixture_id("mel-bedi-nikhil")]
    legacy_family_ids = [
        fixture_id("legacy-family", "mel-bedi-mira"),
        fixture_id("legacy-family", "mel-bedi-nikhil"),
    ]
    legacy_link_ids = [
        fixture_id("legacy-family-link", "mel-bedi-mira"),
        fixture_id("legacy-family-link", "mel-bedi-nikhil"),
    ]
    for sangat_id, family_id, link_id in zip(sangat_ids, legacy_family_ids, legacy_link_ids):
        session.add(
            Sangat(
                id=sangat_id,
                centre_id=fixture_id("centre", "melbourne"),
                first_name="Legacy",
                last_name="Kaur",
                gender=GenderEnum.FEMALE,
            )
        )
        session.add(
            Family(
                id=family_id,
                centre_id=fixture_id("centre", "melbourne"),
            )
        )
        session.add(
            FamilySangat(
                id=link_id,
                family_id=family_id,
                sangat_id=sangat_id,
            )
        )
    session.commit()

    first = seed_demo_data(session)
    second = seed_demo_data(session)

    links = session.exec(select(FamilySangat).where(FamilySangat.sangat_id.in_(sangat_ids))).all()
    assert first == second == fixtures.demo_expected_counts()
    assert {link.id for link in links} == set(legacy_link_ids)
    assert {link.family_id for link in links} == {fixture_id("family", "mel-bedi-family")}
    family = session.get(Family, fixture_id("family", "mel-bedi-family"))
    assert family is not None
    assert family.suburb == "Preston"


def test_demo_seed_includes_operational_fixture_shape(session: Session):
    seed_demo_data(session)

    assert session.exec(select(Sangat)).all()
    expected = fixtures.demo_expected_counts()
    model_counts = {
        "event": len(session.exec(select(Event)).all()),
        "event_type": len(session.exec(select(EventType)).all()),
        "family": len(session.exec(select(Family)).all()),
        "family_sangat": len(session.exec(select(FamilySangat)).all()),
        "sangat": len(session.exec(select(Sangat)).all()),
        "sangat_address": len(session.exec(select(SangatAddress)).all()),
        "rotation_cycle": len(session.exec(select(RotationCycle)).all()),
        "rotation_proposal": len(session.exec(select(RotationProposal)).all()),
        "seva": len(session.exec(select(Seva)).all()),
        "seva_area": len(session.exec(select(SevaArea)).all()),
        "sevadar": len(session.exec(select(Sevadar)).all()),
        "waitlist_contact_attempt": len(session.exec(select(WaitlistContactAttempt)).all()),
        "waitlist_entry": len(session.exec(select(WaitlistEntry)).all()),
        "waitlist_type": len(session.exec(select(WaitlistType)).all()),
    }
    legacy = fixtures._read_fixture(
        fixtures.FIXTURE_ROOT / "reference" / "legacy_configuration.json"
    )
    legacy_event_type_codes = {row["type_code"] for row in legacy["events"]} | {
        row["event_type_id"] for row in legacy["seva_area_details"]
    }
    legacy_area_count = (
        len({(row["event_type_id"], row["category_id"]) for row in legacy["seva_area_details"]})
        + len(
            {
                (row["event_type_id"], row["category_id"], row["seva_area_id"])
                for row in legacy["seva_area_details"]
            }
        )
        + len({row["id"] for row in legacy["seva_area_details"]})
    )
    parent_count = len(
        session.exec(
            select(Centre).where(Centre.hierarchy_role == CentreHierarchyRole.PARENT)
        ).all()
    )
    legacy_additions = {
        "event": len(legacy["events"]),
        "event_type": len(legacy_event_type_codes),
        "seva_area": legacy_area_count * parent_count,
    }
    for table, count in model_counts.items():
        assert count == expected[table] + legacy_additions.get(table, 0)
    assert session.exec(select(WaitlistType).where(WaitlistType.code == "SATSANG")).one()

    centre_codes = {centre.code for centre in session.exec(select(Centre)).all()}
    assert {"MEL", "SYD", "HBA", "LST", "DRW"}.issubset(centre_codes)
    assert "ADL" in centre_codes
    assert len(session.exec(select(Sangat)).all()) == 39
    assert len(session.exec(select(Sevadar)).all()) == 34
    assert session.exec(select(Sevadar).where(Sevadar.email == "divya.menon@example.invalid")).one()
    assert (
        session.exec(select(Sevadar).where(Sevadar.email == "harpreet.kaur@example.invalid"))
        .one()
        .email
        == "harpreet.kaur@example.invalid"
    )
    assert (
        session.exec(select(Sevadar).where(Sevadar.simsv1_sevadar_id == 9130)).one().status.value
        == "Blocked"
    )

    sevadar_by_email = {
        sevadar.email: sevadar for sevadar in session.exec(select(Sevadar)).all() if sevadar.email
    }
    assert sevadar_by_email["mira.bedi@example.invalid"].current_occupation == "Operations analyst"
    assert session.get(
        Sangat, sevadar_by_email["leela.shah@example.invalid"].sangat_id
    ).centre_id == fixture_id("centre", "hobart-satellite")
    assert session.get(Sangat, fixture_id("member", "drw-gill-sohan")).centre_id == fixture_id(
        "centre", "darwin-satellite"
    )

    proposals = session.exec(select(RotationProposal)).all()
    assert {proposal.action for proposal in proposals} == {
        ProposalAction.KEEP,
        ProposalAction.ROTATE,
        ProposalAction.NEW,
    }
    assert any(proposal.from_waitlist for proposal in proposals)
    proposal_sangat_ids = {proposal.sangat_id for proposal in proposals}
    proposal_sangats = session.exec(select(Sangat).where(Sangat.id.in_(proposal_sangat_ids))).all()
    assert {sangat.centre_id for sangat in proposal_sangats} == {fixture_id("centre", "melbourne")}

    assert all(
        sevadar.email and sevadar.email.endswith(".invalid")
        for sevadar in session.exec(select(Sevadar)).all()
    )
    assert all(
        sangat.mobile and sangat.mobile.startswith("+61491570")
        for sangat in session.exec(select(Sangat)).all()
    )


def test_demo_seed_replaces_obsolete_community_taxonomy(session: Session):
    seed_reference_data(session)
    event_type = EventType(
        id=fixture_id("event-type", "weekly-satsang"),
        code="SATSANG",
        name="Weekly satsang",
    )
    category = SevaArea(
        id=fixture_id("seva-area", "community-seva"),
        parent_centre_id=fixture_id("centre", "melbourne"),
        event_type_id=event_type.id,
        name="Community Seva",
        code="REGS.COMMUNITY",
        depth=0,
    )
    area = SevaArea(
        id=fixture_id("seva-area", "kitchen"),
        parent_centre_id=fixture_id("centre", "melbourne"),
        event_type_id=event_type.id,
        parent_id=category.id,
        name="Kitchen",
        code="REGS.KITCHEN",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=fixture_id("centre", "melbourne"),
        event_type_id=event_type.id,
        parent_id=area.id,
        name="Kitchen",
        code="REGS.KITCHEN.KITCHEN",
        depth=2,
    )
    cycle = RotationCycle(
        id=fixture_id("rotation-cycle", "mel-community-2026"),
        centre_id=fixture_id("centre", "melbourne"),
        category_area_id=category.id,
        name="Melbourne community seva 2026",
        cycle_year=2026,
    )
    session.add(event_type)
    session.add(category)
    session.add(area)
    session.add(leaf)
    session.add(cycle)
    session.commit()

    seed_demo_data(session)

    assert session.get(SevaArea, category.id) is None
    assert session.get(SevaArea, area.id) is None
    assert session.get(EventType, event_type.id) is None
    assert session.get(RotationCycle, cycle.id) is None
    assert session.get(SevaArea, fixture_id("legacy-seva-category", "REGS:SATNG")).name == "Satsang"
    assert session.get(SevaArea, fixture_id("legacy-seva-sub-area", "1088")).name == "Kitchen/Tea"


def test_reference_seed_imports_legacy_non_person_configuration(session: Session):
    seed_reference_data(session)
    payload = fixtures._read_fixture(
        fixtures.FIXTURE_ROOT / "reference" / "legacy_configuration.json"
    )

    assert session.exec(select(LegacyConfigurationCode)).all() == []
    assert len(payload["certificates"]) == 14
    assert not any("covid" in str(row["name"]).casefold() for row in payload["certificates"])
    assert not any(
        str(row["name"]).strip().casefold() == "third booster" for row in payload["certificates"]
    )
    assert not any("covid" in str(row).casefold() for row in payload["codes"])
    assert len(session.exec(select(CertificateType)).all()) == len(payload["certificates"]) * 6
    assert len(session.exec(select(SevadarDocumentType)).all()) == len(payload["documents"]) * 6
    assert session.exec(select(Centre).where(Centre.code == "ADL")).one().name == "Adelaide"
    assert session.exec(select(EventType).where(EventType.code == "master_tour")).one()
    event_type_codes = {row.code for row in session.exec(select(EventType)).all()}
    assert event_type_codes == {"master_tour", "regular_seva"}
    area_codes = {row.code for row in session.exec(select(SevaArea)).all()}
    assert "MASTR.ADMTN" not in area_codes
    assert "REGS.ADMTN" not in area_codes
    assert session.exec(select(Event).where(Event.name == "Regular Satsang Melbourne")).one()
    historical_event = session.exec(
        select(Event).where(Event.name == "Master Tour Sydney 1996")
    ).one()
    assert not historical_event.is_active
    assert session.exec(select(SevaArea).where(SevaArea.name == "Administration")).first()


def test_legacy_configuration_rejects_unapproved_person_fields():
    payload = fixtures._read_fixture(
        fixtures.FIXTURE_ROOT / "reference" / "legacy_configuration.json"
    )
    payload["events"][0]["full_name"] = "Imported Person"

    with pytest.raises(ValueError, match="unexpected fields"):
        fixtures._validate_legacy_configuration_payload(payload)


def test_legacy_configuration_rejects_removed_demo_data():
    payload = fixtures._read_fixture(
        fixtures.FIXTURE_ROOT / "reference" / "legacy_configuration.json"
    )
    payload["certificates"] = [{**payload["certificates"][0], "name": "COVID Example Certificate"}]

    with pytest.raises(ValueError, match="removed"):
        fixtures._validate_legacy_configuration_payload(payload)

    payload = fixtures._read_fixture(
        fixtures.FIXTURE_ROOT / "reference" / "legacy_configuration.json"
    )
    payload["codes"].append({**payload["codes"][0], "long_description": "COVID vaccination"})

    with pytest.raises(ValueError, match="COVID"):
        fixtures._validate_legacy_configuration_payload(payload)


def test_operational_fixture_contact_policy_rejects_source_like_values():
    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["sangats"][0]["email"] = "person@example.com"

    with pytest.raises(ValueError, match=".invalid"):
        fixtures.validate_operational_fixture_payload(payload)

    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["sangats"][0]["mobile"] = "+61412345678"

    with pytest.raises(ValueError, match="reserved"):
        fixtures.validate_operational_fixture_payload(payload)


def test_additional_profiles_reject_unexpected_fields():
    payload = fixtures._read_fixture(fixtures.SYNTHETIC_PROFILES_FIXTURE)
    payload["sangats"][0]["source_name"] = "Imported"

    with pytest.raises(ValueError, match="unexpected fields"):
        fixtures._validate_synthetic_profile_payload(payload)

    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["sangats"][0]["mobile"] = "+61491570001"

    with pytest.raises(ValueError, match="reserved"):
        fixtures.validate_operational_fixture_payload(payload)


def test_operational_fixture_validation_rejects_duplicate_and_orphan_keys():
    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["sangats"].append(dict(payload["sangats"][0]))

    with pytest.raises(ValueError, match="duplicate fixture key"):
        fixtures.validate_operational_fixture_payload(payload)

    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["families"][0]["sangats"][0]["sangat_key"] = "missing-sangat"

    with pytest.raises(ValueError, match="unknown fixture reference"):
        fixtures.validate_operational_fixture_payload(payload)

    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["waitlist_entries"][0]["assigned_caller_key"] = "missing-user"

    with pytest.raises(ValueError, match="unknown fixture reference"):
        fixtures.validate_operational_fixture_payload(payload)


def test_operational_fixture_validation_rejects_wrong_expected_counts():
    payload = fixtures._read_fixture(fixtures.FIXTURE_ROOT / "demo" / "operational.json")
    payload["expected_counts"]["sangat"] += 1

    with pytest.raises(ValueError, match="expected_counts"):
        fixtures.validate_operational_fixture_payload(payload)


def test_demo_expected_counts_rejects_missing_source_file(tmp_path, monkeypatch):
    reference = tmp_path / "reference"
    demo = tmp_path / "demo"
    reference.mkdir()
    demo.mkdir()
    (reference / "centres.json").write_text(json.dumps({"centres": []}))
    (demo / "users.json").write_text(json.dumps({"users": []}))
    monkeypatch.setattr(fixtures, "FIXTURE_ROOT", tmp_path)

    with pytest.raises(FileNotFoundError):
        fixtures.demo_expected_counts()


def test_demo_seed_restores_existing_rows_with_stable_ids(session: Session):
    seed_demo_data(session)
    sevadar = session.exec(
        select(Sevadar).where(Sevadar.email == "mira.bedi@example.invalid")
    ).one()
    sangat_id = sevadar.sangat_id
    sangat = session.get(Sangat, sangat_id)
    assert sangat is not None
    sangat.first_name = "Changed"
    sangat.mobile = "+61000000000"
    session.add(sangat)
    session.commit()

    seed_demo_data(session)

    restored = session.get(Sangat, sangat_id)
    assert restored is not None
    assert restored.id == fixtures.sangat_fixture_id("mel-bedi-mira")
    assert restored.first_name == "Mira"
    assert restored.mobile == "+61491570006"


def test_production_startup_rejects_demo_marker(session: Session, engine, monkeypatch):
    seed_demo_data(session)
    monkeypatch.setattr(fixtures.settings, "APP_ENV", "production")
    monkeypatch.setattr(fixtures, "engine", engine)

    with pytest.raises(RuntimeError, match="demo fixture marker"):
        fixtures.assert_no_demo_dataset_in_production()


def test_cli_rejects_unsafe_database_name(monkeypatch, capsys):
    monkeypatch.setenv("DB_URL", "sqlite:///./db.sqlite3")

    assert main(["verify-test-database"]) == 1
    assert "refusing unsafe database name" in capsys.readouterr().out


def test_cli_rejects_demo_seed_in_production(monkeypatch, capsys):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DB_URL", "sqlite:///./.local/test-sims.db")

    assert main(["seed", "demo"]) == 1
    assert "refusing to seed demo data in production" in capsys.readouterr().out


def test_seed_functions_reject_production_environment(session, monkeypatch):
    monkeypatch.setattr(fixtures.settings, "APP_ENV", "production")

    with pytest.raises(RuntimeError, match="not allowed in production"):
        seed_reference_data(session)
