"""Conversation application service with ownership checks."""

from __future__ import annotations

from typing import List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models.conversation import Conversation
from app.db.models.message import Message
from app.db.models.user import User
from app.repositories import conversation_repository
from app.services.storage_service import StorageService

logger = get_logger(__name__)


class ConversationNotFoundError(Exception):
    """Raised when a conversation is missing or not owned by the current user."""


def create_conversation(
    db: Session,
    *,
    user: User,
    title: str = "New Chat",
) -> Conversation:
    conversation = conversation_repository.create_conversation(
        db, user_id=user.id, title=title or "New Chat"
    )
    db.commit()
    db.refresh(conversation)
    return conversation


def list_conversations(db: Session, *, user: User) -> List[Conversation]:
    return conversation_repository.list_user_conversations(db, user_id=user.id)


def get_conversation(
    db: Session,
    *,
    user: User,
    conversation_public_id: UUID,
) -> Conversation:
    conversation = conversation_repository.get_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user.id,
    )
    if conversation is None:
        raise ConversationNotFoundError()
    return conversation


def rename_conversation(
    db: Session,
    *,
    user: User,
    conversation_public_id: UUID,
    title: str,
) -> Conversation:
    conversation = conversation_repository.update_user_conversation_title(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user.id,
        title=title,
    )
    if conversation is None:
        raise ConversationNotFoundError()
    db.commit()
    db.refresh(conversation)
    return conversation


def _collect_conversation_file_paths(db: Session, conversation: Conversation) -> list[str]:
    """Gather storage-relative paths owned by this conversation before DB delete."""
    paths: list[str] = []
    for message in conversation.messages:
        if message.image_path:
            paths.append(message.image_path)
    for asset in conversation.assets:
        if asset.file_path:
            paths.append(asset.file_path)
    pending = conversation.pending_state
    if pending is not None and pending.source_image_path:
        paths.append(pending.source_image_path)
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for path in paths:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def delete_conversation(
    db: Session,
    *,
    user: User,
    conversation_public_id: UUID,
    storage: Optional[StorageService] = None,
) -> None:
    """Delete an owned conversation and best-effort remove its disk files."""
    conversation = conversation_repository.get_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user.id,
    )
    if conversation is None:
        raise ConversationNotFoundError()

    # Eager-load related collections for path collection
    _ = list(conversation.messages)
    _ = list(conversation.assets)
    _ = conversation.pending_state
    file_paths = _collect_conversation_file_paths(db, conversation)

    deleted = conversation_repository.delete_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user.id,
    )
    if not deleted:
        raise ConversationNotFoundError()
    db.commit()

    if storage is not None:
        for path in file_paths:
            try:
                storage.delete_if_exists(path)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to delete storage path %s: %s", path, exc)


def list_messages(
    db: Session,
    *,
    user: User,
    conversation_public_id: UUID,
) -> List[Message]:
    messages = conversation_repository.list_user_conversation_messages(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user.id,
    )
    if messages is None:
        raise ConversationNotFoundError()
    return messages
