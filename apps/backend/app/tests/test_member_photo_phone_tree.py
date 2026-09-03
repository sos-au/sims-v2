"""Member photo boundary and household phone-tree file coverage."""

from __future__ import annotations

import io

import pytest
from PIL import Image
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _admin(session: Session, centre_id: str, username: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre_id))
    session.commit()
    return user


def _photo_bytes() -> bytes:
    image = Image.new("RGB", (400, 500), (80, 130, 145))
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


def _pdf_bytes() -> bytes:
    return b"%PDF-1.4\n1 0 obj\n<< /Type /Page >>\nendobj\n%%EOF"


def test_photo_write_is_sevadar_scoped(authz_client, session: Session) -> None:
    centre = _centre(session, "PHOTO")
    user = _admin(session, centre.id, "photo-admin")
    sangat = Sangat(
        centre_id=centre.id, first_name="Photo", last_name="Owner", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    authz_client.set_user(user)

    member_route = authz_client.post(
        f"{API}/sangat/{sangat.id}/photo",
        files={"file": ("photo.jpg", _photo_bytes(), "image/jpeg")},
    )
    assert member_route.status_code in {404, 405}

    uploaded = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/photo",
        files={"file": ("photo.jpg", _photo_bytes(), "image/jpeg")},
        data={"x": "0", "y": "0", "width": "1", "height": "1"},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["photo_url"]
    assert session.get(Sevadar, sevadar.id).photo_file_id


def test_family_phone_tree_upload_replace_and_delete(authz_client, session: Session) -> None:
    centre = _centre(session, "TREE")
    user = _admin(session, centre.id, "tree-admin")
    sangat = Sangat(
        centre_id=centre.id, first_name="Tree", last_name="Owner", gender=GenderEnum.FEMALE
    )
    family = Family(centre_id=centre.id, suburb="Carlton")
    session.add_all([sangat, family])
    session.commit()
    session.refresh(sangat)
    session.refresh(family)
    session.add(FamilySangat(family_id=family.id, sangat_id=sangat.id))
    session.commit()
    authz_client.set_user(user)

    first = authz_client.post(
        f"{API}/families/{family.id}/phone-tree",
        files={"file": ("phone-tree.pdf", _pdf_bytes(), "application/pdf")},
    )
    assert first.status_code == 201, first.text
    first_file_id = first.json()["file_id"]
    assert first.json()["original_filename"] == "phone-tree.pdf"

    detail = authz_client.get(f"{API}/sangat/{sangat.id}")
    assert detail.status_code == 200
    assert detail.json()["phone_tree"]["file_id"] == first_file_id
    assert authz_client.get(f"{API}/files/{first_file_id}").status_code == 200

    second = authz_client.post(
        f"{API}/families/{family.id}/phone-tree",
        files={"file": ("phone-tree-v2.pdf", _pdf_bytes(), "application/pdf")},
    )
    assert second.status_code == 201, second.text
    second_file_id = second.json()["file_id"]
    assert second_file_id != first_file_id
    assert authz_client.get(f"{API}/files/{first_file_id}").status_code == 404

    deleted = authz_client.delete(f"{API}/families/{family.id}/phone-tree")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert authz_client.get(f"{API}/sangat/{sangat.id}").json()["phone_tree"] is None
    assert authz_client.get(f"{API}/files/{second_file_id}").status_code == 404


def test_photo_and_phone_tree_writes_are_centre_scoped(authz_client, session: Session) -> None:
    centre_x = _centre(session, "SCOPE-X")
    centre_y = _centre(session, "SCOPE-Y")
    user = _admin(session, centre_x.id, "scope-admin")
    sangat = Sangat(
        centre_id=centre_y.id, first_name="Scoped", last_name="Person", gender=GenderEnum.FEMALE
    )
    family = Family(centre_id=centre_y.id, suburb="Carlton")
    session.add_all([sangat, family])
    session.commit()
    session.refresh(sangat)
    session.refresh(family)
    session.add_all(
        [
            Sevadar(sangat_id=sangat.id),
            FamilySangat(family_id=family.id, sangat_id=sangat.id),
        ]
    )
    session.commit()
    sevadar = session.exec(select(Sevadar).where(Sevadar.sangat_id == sangat.id)).one()
    authz_client.set_user(user)

    photo = authz_client.post(
        f"{API}/sevadars/{sevadar.id}/photo",
        files={"file": ("photo.jpg", _photo_bytes(), "image/jpeg")},
        data={"x": "0", "y": "0", "width": "1", "height": "1"},
    )
    phone_tree = authz_client.post(
        f"{API}/families/{family.id}/phone-tree",
        files={"file": ("phone-tree.pdf", _pdf_bytes(), "application/pdf")},
    )

    assert photo.status_code == 403
    assert phone_tree.status_code == 403
