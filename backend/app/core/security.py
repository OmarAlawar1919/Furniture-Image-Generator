"""Password hashing and JWT helpers (Phase 5 restored source)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import Settings, get_settings

# Argon2id defaults from argon2-cffi (time/memory/parallelism)
_password_hasher = PasswordHasher()


def hash_password(plain_password: str) -> str:
    """Hash a password with Argon2. Never store the plain text."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Return True if the plain password matches the stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False
    except Exception:  # noqa: BLE001 — treat malformed hashes as invalid
        return False


def create_access_token(
    *,
    subject: str,
    settings: Optional[Settings] = None,
    extra_claims: Optional[dict[str, Any]] = None,
) -> str:
    """Create a signed JWT access token with expiration.

    ``subject`` is the user ``public_id`` UUID string.
    """
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=cfg.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": expire,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_access_token(
    token: str,
    *,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Decode and validate a JWT. Raises ``jwt.PyJWTError`` subclasses on failure."""
    cfg = settings or get_settings()
    return jwt.decode(
        token,
        cfg.jwt_secret_key,
        algorithms=[cfg.jwt_algorithm],
        options={"require": ["exp", "sub"]},
    )


def parse_subject_uuid(subject: str) -> UUID:
    """Parse the JWT subject as a UUID (user.public_id)."""
    return UUID(subject)
