"""Auth and user API schemas (Pydantic v2). Never expose password_hash."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import get_settings
from app.utils.username import is_valid_username_format, normalize_username


class SignupRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    display_name: Optional[str] = Field(default=None, max_length=128)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        settings = get_settings()
        normalized = normalize_username(value)
        if len(normalized) < settings.username_min_length:
            raise ValueError(
                f"Username must be at least {settings.username_min_length} characters"
            )
        if len(normalized) > settings.username_max_length:
            raise ValueError(
                f"Username must be at most {settings.username_max_length} characters"
            )
        if not is_valid_username_format(normalized):
            raise ValueError(
                "Username may only contain lowercase letters, digits, "
                "underscores, and hyphens, and must start with a letter or digit"
            )
        return normalized

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        settings = get_settings()
        if len(value) < settings.password_min_length:
            raise ValueError(
                f"Password must be at least {settings.password_min_length} characters"
            )
        return value


class LoginRequest(BaseModel):
    username: str
    password: str

    @field_validator("username")
    @classmethod
    def normalize(cls, value: str) -> str:
        return normalize_username(value)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_id: UUID
    username: str
    display_name: Optional[str] = None
    is_active: bool
    created_at: datetime
