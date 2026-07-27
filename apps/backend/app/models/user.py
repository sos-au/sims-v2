"""User, Role, Permission and UserCentreRole models."""

from datetime import datetime
from typing import Optional

from sqlmodel import Field, Relationship, SQLModel

from app.models.base import AuditBase


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------


class User(AuditBase, table=True):
    __tablename__ = "user"

    clerk_user_id: str = Field(max_length=64, unique=True, nullable=False, index=True)
    email: str = Field(max_length=255, unique=True, nullable=False, index=True)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    is_active: bool = Field(default=True, nullable=False)
    last_login_at: Optional[datetime] = Field(default=None, nullable=True)

    # Relationships
    centre_roles: list["UserCentreRole"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={"foreign_keys": "[UserCentreRole.user_id]"},
    )


# ---------------------------------------------------------------------------
# Role
# ---------------------------------------------------------------------------


class Role(AuditBase, table=True):
    __tablename__ = "role"

    name: str = Field(max_length=100, nullable=False)
    description: Optional[str] = Field(default=None, nullable=True)
    is_default: bool = Field(default=False, nullable=False)
    is_national: bool = Field(default=False, nullable=False)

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

    role_id: str = Field(
        foreign_key="role.id", primary_key=True, max_length=36, nullable=False
    )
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
    granted_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    granted_by: Optional[str] = Field(default=None, foreign_key="user.id", max_length=36)
    expires_at: Optional[datetime] = Field(default=None, nullable=True)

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
    clerk_user_id: str
    email: str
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
