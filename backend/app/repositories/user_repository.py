"""User repository."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.user import User


def get_user_by_id(db: Session, user_id: int) -> Optional[User]:
    return db.get(User, user_id)


def get_user_by_public_id(db: Session, public_id: UUID) -> Optional[User]:
    stmt = select(User).where(User.public_id == public_id)
    return db.scalars(stmt).first()


def get_user_by_username(db: Session, username: str) -> Optional[User]:
    stmt = select(User).where(User.username == username)
    return db.scalars(stmt).first()


def create_user(
    db: Session,
    *,
    username: str,
    password_hash: str,
    display_name: Optional[str] = None,
) -> User:
    user = User(
        username=username,
        password_hash=password_hash,
        display_name=display_name,
    )
    db.add(user)
    db.flush()
    db.refresh(user)
    return user
