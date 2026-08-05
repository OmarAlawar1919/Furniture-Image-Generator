"""Conversation routes with strict per-user isolation."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.api.dependencies import CurrentUser, DbSession
from app.schemas.conversations import (
    ConversationCreate,
    ConversationOut,
    ConversationUpdate,
    MessageListOut,
    MessageOut,
)
from app.services import conversation_service

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Conversation not found",
    )


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    db: DbSession,
    current_user: CurrentUser,
) -> ConversationOut:
    conversation = conversation_service.create_conversation(
        db,
        user=current_user,
        title=payload.title or "New Chat",
    )
    return ConversationOut.model_validate(conversation)


@router.get("", response_model=list[ConversationOut])
def list_conversations(
    db: DbSession,
    current_user: CurrentUser,
) -> list[ConversationOut]:
    items = conversation_service.list_conversations(db, user=current_user)
    return [ConversationOut.model_validate(c) for c in items]


@router.get("/{conversation_id}", response_model=ConversationOut)
def get_conversation(
    conversation_id: UUID,
    db: DbSession,
    current_user: CurrentUser,
) -> ConversationOut:
    try:
        conversation = conversation_service.get_conversation(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
        )
    except conversation_service.ConversationNotFoundError:
        raise _not_found() from None
    return ConversationOut.model_validate(conversation)


@router.patch("/{conversation_id}", response_model=ConversationOut)
def rename_conversation(
    conversation_id: UUID,
    payload: ConversationUpdate,
    db: DbSession,
    current_user: CurrentUser,
) -> ConversationOut:
    try:
        conversation = conversation_service.rename_conversation(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
            title=payload.title,
        )
    except conversation_service.ConversationNotFoundError:
        raise _not_found() from None
    return ConversationOut.model_validate(conversation)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_conversation(
    conversation_id: UUID,
    db: DbSession,
    current_user: CurrentUser,
    request: Request,
) -> Response:
    storage = getattr(request.app.state, "storage", None)
    try:
        conversation_service.delete_conversation(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
            storage=storage,
        )
    except conversation_service.ConversationNotFoundError:
        raise _not_found() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{conversation_id}/messages", response_model=MessageListOut)
def list_messages(
    conversation_id: UUID,
    db: DbSession,
    current_user: CurrentUser,
) -> MessageListOut:
    try:
        messages = conversation_service.list_messages(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
        )
    except conversation_service.ConversationNotFoundError:
        raise _not_found() from None

    # Map message_id -> asset for authenticated image URLs (owner-scoped)
    from sqlalchemy import select

    from app.db.models.generated_asset import GeneratedAsset
    from app.repositories import conversation_repository as conv_repo

    conversation = conv_repo.get_user_conversation(
        db,
        conversation_public_id=conversation_id,
        user_id=current_user.id,
    )
    asset_by_message: dict[int, GeneratedAsset] = {}
    if conversation is not None:
        rows = db.scalars(
            select(GeneratedAsset).where(
                GeneratedAsset.user_id == current_user.id,
                GeneratedAsset.conversation_id == conversation.id,
                GeneratedAsset.message_id.is_not(None),
            )
        ).all()
        for asset in rows:
            if asset.message_id is not None:
                asset_by_message[asset.message_id] = asset

    payload: list[MessageOut] = []
    for m in messages:
        asset = asset_by_message.get(m.id)
        image_id = asset.public_id if asset is not None else None
        image_url = f"/api/assets/{asset.public_id}" if asset is not None else None
        payload.append(
            MessageOut(
                public_id=m.public_id,
                role=m.role.value if hasattr(m.role, "value") else str(m.role),
                content=m.content,
                message_type=(
                    m.message_type.value
                    if hasattr(m.message_type, "value")
                    else str(m.message_type)
                ),
                image_path=None,  # Do not expose storage layout to clients
                status=m.status,
                ai_classification=m.ai_classification,
                created_at=m.created_at,
                image_id=image_id,
                image_url=image_url,
            )
        )

    return MessageListOut(conversation_id=conversation_id, messages=payload)
