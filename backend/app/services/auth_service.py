"""Authentication application service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models.user import User
from app.repositories import user_repository
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse, UserPublic


class AuthError(Exception):
    """Base auth failure."""


class UsernameTakenError(AuthError):
    pass


class InvalidCredentialsError(AuthError):
    """Generic login failure (do not reveal whether username exists)."""


def signup(db: Session, payload: SignupRequest, settings: Settings | None = None) -> User:
    cfg = settings or get_settings()
    existing = user_repository.get_user_by_username(db, payload.username)
    if existing is not None:
        raise UsernameTakenError("Username is already taken")

    user = user_repository.create_user(
        db,
        username=payload.username,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name or payload.username,
    )
    db.commit()
    db.refresh(user)
    return user


def login(db: Session, payload: LoginRequest, settings: Settings | None = None) -> TokenResponse:
    cfg = settings or get_settings()
    user = user_repository.get_user_by_username(db, payload.username)
    if user is None or not user.is_active:
        raise InvalidCredentialsError("Invalid username or password")
    if not verify_password(payload.password, user.password_hash):
        raise InvalidCredentialsError("Invalid username or password")

    token = create_access_token(subject=str(user.public_id), settings=cfg)
    return TokenResponse(access_token=token)


def user_to_public(user: User) -> UserPublic:
    return UserPublic.model_validate(user)
