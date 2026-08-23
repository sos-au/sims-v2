"""Protect custom role centre ownership and centre deletion semantics."""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.role_enum import NATIONAL_ONLY_PERMISSIONS, ROLE_META, role_id

revision = "0112_role_owner_centre_integrity"
down_revision = "0111_temporal_role_assignments"
branch_labels = None
depends_on = None


def _record_role_repair(
    bind,
    audit_table,
    *,
    role_id_value: str,
    field: str,
    old_value: object,
    new_value: object,
    centre_id: str | None = None,
) -> None:
    now = utc_now()
    bind.execute(
        sa.insert(audit_table).values(
            id=new_uuid(),
            created_by="system",
            created_at=now,
            updated_by="system",
            updated_at=now,
            entity_type="role",
            entity_id=role_id_value,
            centre_id=centre_id,
            action="role.reconcile.system",
            event_class="SYSTEM_IMPORT",
            source="SYSTEM",
            schema_version=1,
            field=field,
            old_value=json.dumps(old_value, sort_keys=True),
            new_value=json.dumps(new_value, sort_keys=True),
            reason="Role ownership migration reconciliation.",
            redaction_policy="security-v2",
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    role_table = sa.table(
        "role",
        sa.column("id", sa.String()),
        sa.column("name", sa.String()),
        sa.column("label", sa.String()),
        sa.column("label_key", sa.String()),
        sa.column("is_system", sa.Boolean()),
        sa.column("is_active", sa.Boolean()),
        sa.column("is_national", sa.Boolean()),
        sa.column("owner_centre_id", sa.String()),
        sa.column("updated_by", sa.String()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    assignment_table = sa.table(
        "user_centre_role",
        sa.column("role_id", sa.String()),
        sa.column("centre_id", sa.String()),
        sa.column("valid_from", sa.DateTime(timezone=True)),
        sa.column("expires_at", sa.DateTime(timezone=True)),
        sa.column("revoked_at", sa.DateTime(timezone=True)),
    )
    role_permission_table = sa.table(
        "role_permission",
        sa.column("role_id", sa.String()),
        sa.column("permission_id", sa.String()),
    )
    permission_table = sa.table(
        "permission",
        sa.column("id", sa.String()),
        sa.column("code", sa.String()),
    )
    audit_table = sa.table(
        "audit_log",
        sa.column("id", sa.String()),
        sa.column("created_by", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_by", sa.String()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("entity_type", sa.String()),
        sa.column("entity_id", sa.String()),
        sa.column("centre_id", sa.String()),
        sa.column("action", sa.String()),
        sa.column("event_class", sa.String()),
        sa.column("source", sa.String()),
        sa.column("schema_version", sa.Integer()),
        sa.column("field", sa.String()),
        sa.column("old_value", sa.String()),
        sa.column("new_value", sa.String()),
        sa.column("reason", sa.String()),
        sa.column("redaction_policy", sa.String()),
    )
    known_role_ids = [role_id(role) for role in ROLE_META]
    used_label_keys = {
        row[0]
        for row in bind.execute(
            sa.select(role_table.c.label_key).where(role_table.c.label_key.is_not(None))
        )
    }
    for role, metadata in ROLE_META.items():
        label = metadata["label"]
        label_key = " ".join(label.strip().casefold().split())
        existing = bind.execute(
            sa.select(role_table.c.label, role_table.c.label_key).where(
                role_table.c.id == role_id(role)
            )
        ).first()
        if existing is not None and (existing.label != label or existing.label_key != label_key):
            now = utc_now()
            bind.execute(
                sa.update(role_table)
                .where(role_table.c.id == role_id(role))
                .values(label=label, label_key=label_key, updated_by="system", updated_at=now)
            )
            _record_role_repair(
                bind,
                audit_table,
                role_id_value=role_id(role),
                field="label",
                old_value={"label": existing.label, "label_key": existing.label_key},
                new_value={"label": label, "label_key": label_key},
            )
        used_label_keys.add(label_key)
    legacy_label_rows = bind.execute(
        sa.select(
            role_table.c.id, role_table.c.name, role_table.c.label, role_table.c.label_key
        ).where(
            sa.or_(role_table.c.label.is_(None), role_table.c.label_key.is_(None)),
            role_table.c.id.not_in(known_role_ids),
        )
    ).all()
    for legacy_role_id, name, label, label_key in legacy_label_rows:
        resolved_label = " ".join(str(label or name).replace("_", " ").split()).title()
        resolved_label = resolved_label[:120] or "Legacy role"
        resolved_key = " ".join(resolved_label.casefold().split())
        if resolved_key in used_label_keys:
            suffix = f" (legacy {str(legacy_role_id)[:8]})"
            resolved_label = f"{resolved_label[: 120 - len(suffix)]}{suffix}"
            resolved_key = " ".join(resolved_label.casefold().split())
        now = utc_now()
        bind.execute(
            sa.update(role_table)
            .where(role_table.c.id == legacy_role_id)
            .values(
                label=resolved_label,
                label_key=resolved_key,
                updated_by="system",
                updated_at=now,
            )
        )
        _record_role_repair(
            bind,
            audit_table,
            role_id_value=legacy_role_id,
            field="label",
            old_value={"label": label, "label_key": label_key},
            new_value={"label": resolved_label, "label_key": resolved_key},
        )
        used_label_keys.add(resolved_key)
    legacy_system_roles = (
        bind.execute(
            sa.select(role_table.c.id).where(
                role_table.c.id.not_in(known_role_ids), role_table.c.is_system == sa.true()
            )
        )
        .scalars()
        .all()
    )
    bind.execute(
        sa.update(role_table).where(role_table.c.id.not_in(known_role_ids)).values(is_system=False)
    )
    for legacy_role_id in legacy_system_roles:
        _record_role_repair(
            bind,
            audit_table,
            role_id_value=legacy_role_id,
            field="is_system",
            old_value=True,
            new_value=False,
        )
    national_only_permission_ids = (
        bind.execute(
            sa.select(permission_table.c.id).where(
                permission_table.c.code.in_(NATIONAL_ONLY_PERMISSIONS)
            )
        )
        .scalars()
        .all()
    )
    invalid_permission_links: list[tuple[str, str]] = []
    if national_only_permission_ids:
        invalid_permission_links = bind.execute(
            sa.select(role_permission_table.c.role_id, permission_table.c.code)
            .join(permission_table, permission_table.c.id == role_permission_table.c.permission_id)
            .join(role_table, role_table.c.id == role_permission_table.c.role_id)
            .where(
                role_permission_table.c.permission_id.in_(national_only_permission_ids),
                role_table.c.is_national == sa.false(),
            )
        ).all()
        bind.execute(
            sa.delete(role_permission_table).where(
                role_permission_table.c.permission_id.in_(national_only_permission_ids),
                role_permission_table.c.role_id.in_(
                    sa.select(role_table.c.id).where(role_table.c.is_national == sa.false())
                ),
            )
        )
    for role_permission_id, permission_code in invalid_permission_links:
        _record_role_repair(
            bind,
            audit_table,
            role_id_value=role_permission_id,
            field="role_permission",
            old_value={"permission": permission_code},
            new_value={"decision": "removed_national_only_permission"},
        )
    zero_permission_roles = (
        bind.execute(
            sa.select(role_table.c.id).where(
                role_table.c.is_system == sa.false(),
                role_table.c.is_active == sa.true(),
                ~sa.select(role_permission_table.c.role_id)
                .where(role_permission_table.c.role_id == role_table.c.id)
                .exists(),
            )
        )
        .scalars()
        .all()
    )
    for zero_permission_role_id in zero_permission_roles:
        bind.execute(
            sa.update(role_table)
            .where(role_table.c.id == zero_permission_role_id)
            .values(is_active=False)
        )
        _record_role_repair(
            bind,
            audit_table,
            role_id_value=zero_permission_role_id,
            field="is_active",
            old_value=True,
            new_value=False,
        )
    legacy_custom_roles = (
        bind.execute(
            sa.select(role_table.c.id).where(
                role_table.c.is_system == sa.false(),
                role_table.c.is_national == sa.false(),
                role_table.c.is_active == sa.true(),
                role_table.c.owner_centre_id.is_(None),
            )
        )
        .scalars()
        .all()
    )
    for legacy_role_id in legacy_custom_roles:
        now = utc_now()
        centre_ids = set(
            bind.execute(
                sa.select(assignment_table.c.centre_id)
                .where(
                    assignment_table.c.role_id == legacy_role_id,
                    assignment_table.c.centre_id.is_not(None),
                    assignment_table.c.revoked_at.is_(None),
                    sa.or_(
                        assignment_table.c.expires_at.is_(None),
                        assignment_table.c.expires_at > now,
                    ),
                )
                .distinct()
            ).scalars()
        )
        if len(centre_ids) == 1:
            owner_centre_id = next(iter(centre_ids))
            bind.execute(
                sa.update(role_table)
                .where(role_table.c.id == legacy_role_id)
                .values(owner_centre_id=owner_centre_id)
            )
            _record_role_repair(
                bind,
                audit_table,
                role_id_value=legacy_role_id,
                field="owner_centre_id",
                old_value=None,
                new_value=owner_centre_id,
                centre_id=owner_centre_id,
            )
        elif not centre_ids:
            bind.execute(
                sa.update(role_table)
                .where(role_table.c.id == legacy_role_id)
                .values(is_active=False)
            )
            _record_role_repair(
                bind,
                audit_table,
                role_id_value=legacy_role_id,
                field="is_active",
                old_value=True,
                new_value=False,
            )
        else:
            bind.execute(
                sa.update(role_table)
                .where(role_table.c.id == legacy_role_id)
                .values(is_active=False)
            )
            _record_role_repair(
                bind,
                audit_table,
                role_id_value=legacy_role_id,
                field="is_active",
                old_value=True,
                new_value=False,
            )
    orphan = bind.execute(
        sa.text(
            "SELECT 1 FROM role r WHERE r.owner_centre_id IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM centre c WHERE c.id = r.owner_centre_id) LIMIT 1"
        )
    ).first()
    if orphan is not None:
        raise RuntimeError("Cannot protect role owners while an owner centre is missing.")
    invalid_national_owner = bind.execute(
        sa.text(
            "SELECT 1 FROM role WHERE is_national = TRUE AND owner_centre_id IS NOT NULL LIMIT 1"
        )
    ).first()
    if invalid_national_owner is not None:
        raise RuntimeError("Cannot protect roles while a national role has an owner centre.")
    invalid_custom_owner = bind.execute(
        sa.text(
            "SELECT 1 FROM role WHERE is_system = FALSE AND is_national = FALSE "
            "AND is_active = TRUE AND owner_centre_id IS NULL LIMIT 1"
        )
    ).first()
    if invalid_custom_owner is not None:
        raise RuntimeError("Cannot protect roles while an active custom role has no owner centre.")
    invalid_assignment = bind.execute(
        sa.text(
            "SELECT 1 FROM user_centre_role u JOIN role r ON r.id = u.role_id "
            "WHERE u.revoked_at IS NULL "
            "AND (u.expires_at IS NULL OR u.expires_at > CURRENT_TIMESTAMP) "
            "AND r.is_active = TRUE AND r.is_system = FALSE AND r.is_national = FALSE "
            "AND (r.owner_centre_id IS NULL OR u.centre_id IS NULL "
            "OR u.centre_id <> r.owner_centre_id) LIMIT 1"
        )
    ).first()
    if invalid_assignment is not None:
        raise RuntimeError("Cannot protect roles while an assignment has an invalid centre scope.")
    if not any(
        index["name"] == "ix_role_owner_centre_id" for index in sa.inspect(bind).get_indexes("role")
    ):
        op.create_index("ix_role_owner_centre_id", "role", ["owner_centre_id"])
    if bind.dialect.name == "sqlite":
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_role_owner_centre_insert
            BEFORE INSERT ON role
            WHEN (NEW.owner_centre_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM centre WHERE id = NEW.owner_centre_id))
              OR (NEW.is_national AND NEW.owner_centre_id IS NOT NULL)
              OR (NEW.is_active AND NOT NEW.is_system AND NOT NEW.is_national
                AND NEW.owner_centre_id IS NULL)
            BEGIN SELECT RAISE(ABORT, 'invalid role owner centre'); END
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_role_owner_centre_update
            BEFORE UPDATE OF owner_centre_id, is_national, is_system, is_active ON role
            WHEN (NEW.owner_centre_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM centre WHERE id = NEW.owner_centre_id))
              OR (NEW.is_national AND NEW.owner_centre_id IS NOT NULL)
              OR (NEW.is_active AND NOT NEW.is_system AND NOT NEW.is_national
                AND NEW.owner_centre_id IS NULL)
            BEGIN SELECT RAISE(ABORT, 'invalid role owner centre'); END
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_role_owner_centre_delete
            BEFORE DELETE ON centre
            WHEN EXISTS (SELECT 1 FROM role WHERE owner_centre_id = OLD.id)
            BEGIN SELECT RAISE(ABORT, 'centre owns a role'); END
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_role_assignment_owner_insert
            BEFORE INSERT ON user_centre_role
            WHEN EXISTS (SELECT 1 FROM role r WHERE r.id = NEW.role_id AND
              (r.is_national AND NEW.centre_id IS NOT NULL OR
               r.is_active AND NOT r.is_system AND NOT r.is_national AND
               (r.owner_centre_id IS NULL OR NEW.centre_id IS NULL OR
                NEW.centre_id <> r.owner_centre_id)))
            BEGIN SELECT RAISE(ABORT, 'invalid role assignment centre'); END
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_role_assignment_owner_update
            BEFORE UPDATE OF role_id, centre_id ON user_centre_role
            WHEN EXISTS (SELECT 1 FROM role r WHERE r.id = NEW.role_id AND
              (r.is_national AND NEW.centre_id IS NOT NULL OR
               r.is_active AND NOT r.is_system AND NOT r.is_national AND
               (r.owner_centre_id IS NULL OR NEW.centre_id IS NULL OR
                NEW.centre_id <> r.owner_centre_id)))
            BEGIN SELECT RAISE(ABORT, 'invalid role assignment centre'); END
            """
        )
        return
    op.create_check_constraint(
        "ck_role_national_owner", "role", "NOT is_national OR owner_centre_id IS NULL"
    )
    op.create_check_constraint(
        "ck_custom_centre_owner",
        "role",
        "is_system OR is_national OR owner_centre_id IS NOT NULL OR NOT is_active",
    )
    if bind.dialect.name != "sqlite":
        op.create_foreign_key(
            "fk_role_owner_centre",
            "role",
            "centre",
            ["owner_centre_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION sims_role_assignment_owner_guard()
            RETURNS trigger LANGUAGE plpgsql AS $guard$
            DECLARE owner_id varchar(36); role_system boolean;
            DECLARE role_national boolean; role_active boolean;
            BEGIN
               SELECT owner_centre_id, is_system, is_national, is_active
               INTO owner_id, role_system, role_national, role_active
              FROM role WHERE id = NEW.role_id;
              IF role_national AND NEW.centre_id IS NOT NULL THEN
                RAISE EXCEPTION 'invalid role assignment centre';
              END IF;
               IF role_active AND NOT role_system AND NOT role_national
                 AND (owner_id IS NULL OR NEW.centre_id IS DISTINCT FROM owner_id) THEN
                RAISE EXCEPTION 'invalid role assignment centre';
              END IF;
              RETURN NEW;
            END;
            $guard$;
            """
        )
        op.execute("DROP TRIGGER IF EXISTS trg_role_assignment_owner ON user_centre_role")
        op.execute(
            """
            CREATE TRIGGER trg_role_assignment_owner
            BEFORE INSERT OR UPDATE OF role_id, centre_id ON user_centre_role
            FOR EACH ROW EXECUTE FUNCTION sims_role_assignment_owner_guard()
            """
        )
    elif bind.dialect.name == "mysql":
        for operation, suffix in (("INSERT", "insert"), ("UPDATE", "update")):
            op.execute(f"DROP TRIGGER IF EXISTS trg_role_assignment_owner_{suffix}")
            op.execute(
                f"""
                CREATE TRIGGER trg_role_assignment_owner_{suffix}
                BEFORE {operation} ON user_centre_role FOR EACH ROW
                BEGIN
                  DECLARE owner_id VARCHAR(36);
                   DECLARE role_system BOOLEAN DEFAULT TRUE;
                   DECLARE role_national BOOLEAN DEFAULT FALSE;
                   DECLARE role_active BOOLEAN DEFAULT TRUE;
                   SELECT owner_centre_id, is_system, is_national, is_active
                   INTO owner_id, role_system, role_national, role_active
                  FROM role WHERE id = NEW.role_id;
                   IF (role_national AND NEW.centre_id IS NOT NULL) OR
                      (role_active AND NOT role_system AND NOT role_national AND
                      (owner_id IS NULL OR NOT (NEW.centre_id <=> owner_id))) THEN
                    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid role assignment centre';
                  END IF;
                END
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for name in (
            "trg_role_owner_centre_insert",
            "trg_role_owner_centre_update",
            "trg_role_owner_centre_delete",
            "trg_role_assignment_owner_insert",
            "trg_role_assignment_owner_update",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {name}")
    else:
        op.drop_constraint("ck_custom_centre_owner", "role", type_="check")
        op.drop_constraint("ck_role_national_owner", "role", type_="check")
        op.drop_constraint("fk_role_owner_centre", "role", type_="foreignkey")
        if bind.dialect.name == "postgresql":
            op.execute("DROP TRIGGER IF EXISTS trg_role_assignment_owner ON user_centre_role")
            op.execute("DROP FUNCTION IF EXISTS sims_role_assignment_owner_guard()")
        elif bind.dialect.name == "mysql":
            op.execute("DROP TRIGGER IF EXISTS trg_role_assignment_owner_insert")
            op.execute("DROP TRIGGER IF EXISTS trg_role_assignment_owner_update")
    if any(
        index["name"] == "ix_role_owner_centre_id" for index in sa.inspect(bind).get_indexes("role")
    ):
        op.drop_index("ix_role_owner_centre_id", table_name="role")
