"""User, Role, Permission and local-auth models."""

from datetime import datetime
from enum import Enum
from typing import Optional

import sqlalchemy as sa
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

from app.core.time import UTCDateTime, utc_now
from app.models.base import AuditBase

# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------


class User(AuditBase, table=True):
    __tablename__ = "user"

    username: str = Field(max_length=255, unique=True, nullable=False, index=True)
    email: Optional[str] = Field(
        default=None, max_length=255, unique=True, nullable=True, index=True
    )
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    is_active: bool = Field(default=True, nullable=False)
    last_login_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    security_version: int = Field(default=1, nullable=False)
    mfa_attempt_count: int = Field(default=0, nullable=False)
    mfa_locked_until: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )

    # Relationships
    centre_roles: list["UserCentreRole"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={"foreign_keys": "[UserCentreRole.user_id]"},
    )


class IdentityProvider(str, Enum):
    LOCAL = "local"


class IdentityAccount(AuditBase, table=True):
    __tablename__ = "identity_account"
    __table_args__ = (
        UniqueConstraint("provider", "issuer", "subject", name="uq_identity_account_subject"),
    )

    user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False, index=True)
    provider: str = Field(max_length=32, nullable=False, index=True)
    issuer: str = Field(max_length=255, nullable=False)
    subject: str = Field(max_length=255, nullable=False)
    email: Optional[str] = Field(default=None, max_length=255, nullable=True, index=True)
    verified_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)


class LocalCredential(AuditBase, table=True):
    __tablename__ = "local_credential"

    user_id: str = Field(
        foreign_key="user.id", max_length=36, nullable=False, unique=True, index=True
    )
    password_hash: str = Field(max_length=128, nullable=False)
    password_salt: str = Field(max_length=64, nullable=False)
    iterations: int = Field(nullable=False)
    password_changed_at: datetime = Field(
        default_factory=utc_now, sa_type=UTCDateTime, nullable=False
    )
    force_change: bool = Field(default=False, nullable=False)


class AuthSession(AuditBase, table=True):
    __tablename__ = "auth_session"

    user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False, index=True)
    token_digest: str = Field(max_length=64, nullable=False, unique=True, index=True)
    csrf_token: str = Field(max_length=64, nullable=False)
    assurance_level: str = Field(default="password", max_length=32, nullable=False)
    restricted: bool = Field(default=False, nullable=False)
    assurance_expires_at: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    mfa_attempt_count: int = Field(default=0, nullable=False)
    mfa_locked_until: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )
    user_security_version: int = Field(nullable=False)
    last_seen_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    idle_expires_at: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    expires_at: datetime = Field(sa_type=UTCDateTime, nullable=False, index=True)
    revoked_at: Optional[datetime] = Field(
        default=None, sa_type=UTCDateTime, nullable=True, index=True
    )


# ---------------------------------------------------------------------------
# Role
# ---------------------------------------------------------------------------


class Role(AuditBase, table=True):
    __tablename__ = "role"

    name: str = Field(max_length=100, nullable=False)
    label: Optional[str] = Field(default=None, max_length=120, nullable=True)
    label_key: Optional[str] = Field(
        default=None, max_length=120, nullable=True, unique=True, index=True
    )
    description: Optional[str] = Field(default=None, nullable=True)
    is_default: bool = Field(default=False, nullable=False)
    is_national: bool = Field(default=False, nullable=False)
    is_system: bool = Field(default=False, nullable=False)
    is_active: bool = Field(default=True, nullable=False)
    version: int = Field(default=1, nullable=False)
    owner_centre_id: Optional[str] = Field(
        default=None,
        foreign_key="centre.id",
        max_length=36,
        nullable=True,
        index=True,
    )

    # Relationships
    permissions: list["RolePermission"] = Relationship(back_populates="role")
    centre_roles: list["UserCentreRole"] = Relationship(back_populates="role")


# ---------------------------------------------------------------------------
# Permission
# ---------------------------------------------------------------------------


class Permission(AuditBase, table=True):
    __tablename__ = "permission"

    code: str = Field(max_length=100, unique=True, nullable=False, index=True)
    module: str = Field(max_length=50, nullable=False)
    description: Optional[str] = Field(default=None, max_length=255)

    # Relationships
    roles: list["RolePermission"] = Relationship(back_populates="permission")


# ---------------------------------------------------------------------------
# RolePermission (junction)
# ---------------------------------------------------------------------------


class RolePermission(SQLModel, table=True):
    __tablename__ = "role_permission"

    role_id: str = Field(foreign_key="role.id", primary_key=True, max_length=36, nullable=False)
    permission_id: str = Field(
        foreign_key="permission.id", primary_key=True, max_length=36, nullable=False
    )

    # Relationships
    role: Optional[Role] = Relationship(back_populates="permissions")
    permission: Optional[Permission] = Relationship(back_populates="roles")


# ---------------------------------------------------------------------------
# UserCentreRole
# ---------------------------------------------------------------------------


class UserCentreRole(AuditBase, table=True):
    __tablename__ = "user_centre_role"

    user_id: str = Field(foreign_key="user.id", max_length=36, nullable=False, index=True)
    centre_id: Optional[str] = Field(
        default=None, foreign_key="centre.id", max_length=36, nullable=True, index=True
    )
    role_id: str = Field(foreign_key="role.id", max_length=36, nullable=False)
    granted_at: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    granted_by: Optional[str] = Field(default=None, foreign_key="user.id", max_length=36)
    valid_from: datetime = Field(default_factory=utc_now, sa_type=UTCDateTime, nullable=False)
    expires_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    revoked_at: Optional[datetime] = Field(default=None, sa_type=UTCDateTime, nullable=True)
    revoked_by: Optional[str] = Field(default=None, foreign_key="user.id", max_length=36)
    grant_source: str = Field(default="ADMIN", max_length=32, nullable=False)
    # A non-national grant with no centre: applies at every active centre at
    # request time, so centres added later are covered.
    all_centres: bool = Field(
        default=False, nullable=False, sa_column_kwargs={"server_default": sa.false()}
    )

    # Relationships
    user: Optional[User] = Relationship(
        back_populates="centre_roles",
        sa_relationship_kwargs={"foreign_keys": "[UserCentreRole.user_id]"},
    )
    role: Optional[Role] = Relationship(back_populates="centre_roles")


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class UserRead(SQLModel):
    id: str
    username: str
    email: Optional[str]
    first_name: Optional[str]
    last_name: Optional[str]
    is_active: bool
    last_login_at: Optional[datetime]


class RoleRead(SQLModel):
    id: str
    name: str
    description: Optional[str]
    is_default: bool
    is_national: bool
