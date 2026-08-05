"""Username normalization helpers."""

from __future__ import annotations

import re

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def normalize_username(username: str) -> str:
    """Strip and lowercase usernames for consistent uniqueness."""
    return username.strip().lower()


def is_valid_username_format(username: str) -> bool:
    """Allow lowercase letters, digits, underscore, hyphen; must start alnum."""
    return bool(USERNAME_PATTERN.fullmatch(username))
