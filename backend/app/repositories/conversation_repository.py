"""Conversation and message repositories with strict user isolation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.conversation import Conversation
from app.db.models.message import Message
from app.db.models.pending_workflow import PendingWorkflowState
from app.db.models.generated_asset import GeneratedAsset


def create_conversation(
    db: Session,
    *,
    user_id: int,
    title: str = "New Chat",
) -> Conversation:
    conversation = Conversation(user_id=user_id, title=title)
    db.add(conversation)
    db.flush()
    db.refresh(conversation)
    return conversation


def list_user_conversations(db: Session, *, user_id: int) -> List[Conversation]:
    """Return conversations owned by ``user_id``, newest activity first."""
    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return list(db.scalars(stmt).all())


def get_user_conversation(
    db: Session,
    *,
    conversation_public_id: UUID,
    user_id: int,
) -> Optional[Conversation]:
    """Fetch a conversation only if it belongs to ``user_id``.

    Always filter by both public_id and user_id — never trust ownership afterward.
    """
    stmt = select(Conversation).where(
        Conversation.public_id == conversation_public_id,
        Conversation.user_id == user_id,
    )
    return db.scalars(stmt).first()


def update_user_conversation_title(
    db: Session,
    *,
    conversation_public_id: UUID,
    user_id: int,
    title: str,
) -> Optional[Conversation]:
    conversation = get_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user_id,
    )
    if conversation is None:
        return None
    conversation.title = title
    conversation.updated_at = datetime.now(timezone.utc)
    db.flush()
    db.refresh(conversation)
    return conversation


def delete_user_conversation(
    db: Session,
    *,
    conversation_public_id: UUID,
    user_id: int,
) -> bool:
    conversation = get_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user_id,
    )
    if conversation is None:
        return False
    db.delete(conversation)
    db.flush()
    return True


def list_user_conversation_messages(
    db: Session,
    *,
    conversation_public_id: UUID,
    user_id: int,
) -> Optional[List[Message]]:
    """Return messages chronologically, or None if conversation not owned by user."""
    conversation = get_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user_id,
    )
    if conversation is None:
        return None
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    )
    return list(db.scalars(stmt).all())


def add_message(
    db: Session,
    *,
    conversation: Conversation,
    role: str,
    content: str,
    message_type: str = "text",
    image_path: Optional[str] = None,
    status: Optional[str] = None,
    ai_classification: Optional[str] = None,
) -> Message:
    from app.db.models.message import MessageRole, MessageType

    message = Message(
        conversation_id=conversation.id,
        role=MessageRole(role),
        content=content,
        message_type=MessageType(message_type),
        image_path=image_path,
        status=status,
        ai_classification=ai_classification,
    )
    conversation.updated_at = datetime.now(timezone.utc)
    db.add(message)
    db.flush()
    db.refresh(message)
    return message


def get_user_pending_state(
    db: Session,
    *,
    conversation_public_id: UUID,
    user_id: int,
) -> Optional[PendingWorkflowState]:
    conversation = get_user_conversation(
        db,
        conversation_public_id=conversation_public_id,
        user_id=user_id,
    )
    if conversation is None:
        return None
    stmt = select(PendingWorkflowState).where(
        PendingWorkflowState.conversation_id == conversation.id,
        PendingWorkflowState.user_id == user_id,
    )
    return db.scalars(stmt).first()


def get_pending_for_conversation(
    db: Session,
    *,
    conversation: Conversation,
    user_id: int,
) -> Optional[PendingWorkflowState]:
    stmt = select(PendingWorkflowState).where(
        PendingWorkflowState.conversation_id == conversation.id,
        PendingWorkflowState.user_id == user_id,
    )
    return db.scalars(stmt).first()


def upsert_pending_state(
    db: Session,
    *,
    user_id: int,
    conversation: Conversation,
    workflow_type: str,
    original_prompt: Optional[str] = None,
    source_image_path: Optional[str] = None,
    state_json: Optional[dict] = None,
) -> PendingWorkflowState:
    """Create or replace the single pending state for this conversation."""
    existing = get_pending_for_conversation(
        db, conversation=conversation, user_id=user_id
    )
    if existing is None:
        existing = PendingWorkflowState(
            user_id=user_id,
            conversation_id=conversation.id,
            workflow_type=workflow_type,
            original_prompt=original_prompt,
            source_image_path=source_image_path,
            state_json=state_json,
        )
        db.add(existing)
    else:
        existing.workflow_type = workflow_type
        existing.original_prompt = original_prompt
        existing.source_image_path = source_image_path
        existing.state_json = state_json
        existing.updated_at = datetime.now(timezone.utc)
    db.flush()
    db.refresh(existing)
    return existing


def clear_pending_state(
    db: Session,
    *,
    conversation: Conversation,
    user_id: int,
) -> None:
    existing = get_pending_for_conversation(
        db, conversation=conversation, user_id=user_id
    )
    if existing is not None:
        db.delete(existing)
        db.flush()


def get_user_asset(
    db: Session,
    *,
    asset_public_id: UUID,
    user_id: int,
) -> Optional[GeneratedAsset]:
    stmt = select(GeneratedAsset).where(
        GeneratedAsset.public_id == asset_public_id,
        GeneratedAsset.user_id == user_id,
    )
    return db.scalars(stmt).first()


def get_latest_conversation_asset(
    db: Session,
    *,
    user_id: int,
    conversation_id: int,
) -> Optional[GeneratedAsset]:
    """Latest generated/edited asset for this user+conversation only."""
    stmt = (
        select(GeneratedAsset)
        .where(
            GeneratedAsset.user_id == user_id,
            GeneratedAsset.conversation_id == conversation_id,
        )
        .order_by(GeneratedAsset.created_at.desc(), GeneratedAsset.id.desc())
    )
    return db.scalars(stmt).first()


def create_asset(
    db: Session,
    *,
    user_id: int,
    conversation_id: int,
    message_id: Optional[int],
    asset_type: str,
    file_path: str,
    mime_type: str,
) -> GeneratedAsset:
    asset = GeneratedAsset(
        user_id=user_id,
        conversation_id=conversation_id,
        message_id=message_id,
        asset_type=asset_type,
        file_path=file_path,
        mime_type=mime_type,
    )
    db.add(asset)
    db.flush()
    db.refresh(asset)
    return asset


def count_user_messages(db: Session, *, conversation_id: int) -> int:
    from sqlalchemy import func

    from app.db.models.message import MessageRole

    stmt = select(func.count()).select_from(Message).where(
        Message.conversation_id == conversation_id,
        Message.role == MessageRole.USER,
    )
    return int(db.scalar(stmt) or 0)