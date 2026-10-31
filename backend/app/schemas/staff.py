"""Staff contract. Authority fields are never accepted from the client."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.permissions import PERMISSIONS


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    login: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)


class SessionView(BaseModel):
    user_id: UUID
    login: str
    csrf_token: str
    restaurants: list[UUID]


class AccessView(BaseModel):
    user_id: UUID
    owner: bool
    permissions: list[str]


class RoleView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    permissions: list[str]
    version: int


class Grants(Input):
    permissions: list[str] = Field(max_length=50)
    version: int = Field(ge=1)

    @field_validator("permissions")
    @classmethod
    def known(cls, value: list[str]) -> list[str]:
        if set(value) - PERMISSIONS:
            raise ValueError("Unknown permission key")
        return sorted(set(value))


class Enroll(Input):
    login: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=12, max_length=128)
    role_id: UUID


class MembershipChange(Input):
    role_id: UUID
    active: bool


class MemberView(BaseModel):
    id: UUID
    login: str
    role_id: UUID | None
    owner: bool
    active: bool


class EventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    actor_id: UUID | None
    action: str
    outcome: str
    target: str | None
    detail: str | None
    created_at: datetime


class PriceChange(Input):
    amount: Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,11})\.[0-9]{2}$")]


class PasswordChange(Input):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
