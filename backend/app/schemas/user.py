from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.settings import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH

Role = Literal["member", "librarian", "admin"]


class UserOut(BaseModel):
    """What the API shows about a user. Never includes the password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: Role
    is_active: bool
    created_at: datetime


class MemberOut(BaseModel):
    """Basic details only, for the librarian's desk lookup."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


class RegisterRequest(BaseModel):
    # extra="forbid": sending {"role": "admin"} is an error, not silently ignored.
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)

    @field_validator("email")
    @classmethod
    def lower_case_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)

    @field_validator("email")
    @classmethod
    def lower_case_email(cls, value: str) -> str:
        return value.strip().lower()


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Seconds until the token expires")
    user: UserOut


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = None

    @field_validator("email")
    @classmethod
    def lower_case_email(cls, value: str | None) -> str | None:
        return value.strip().lower() if value else value

    @model_validator(mode="after")
    def at_least_one_field(self) -> "UserUpdateRequest":
        if self.name is None and self.email is None:
            raise ValueError("send at least one of: name, email")
        return self


class RoleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


class ActiveUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool
