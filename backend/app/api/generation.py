"""AI generation, follow-up, and message create routes."""

from __future__ import annotations

from typing import Annotated, Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)

from app.api.dependencies import CurrentUser, DbSession
from app.core.rate_limit import limiter
from app.schemas.conversations import MessageOut
from app.schemas.generation import GenerationResponse, MessageCreateRequest
from app.services.conversation_service import ConversationNotFoundError
from app.services.generation_service import (
    GenerationError,
    GenerationService,
    ValidationError,
)
from app.services.storage_service import InvalidImageError, OversizedImageError

router = APIRouter(prefix="/api/conversations", tags=["generation"])


def get_generation_service(request: Request) -> GenerationService:
    service = getattr(request.app.state, "generation_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Generation service is not available",
        )
    return service


GenerationSvc = Annotated[GenerationService, Depends(get_generation_service)]


def _rate_limit_generate(request: Request, user_id: int) -> None:
    settings = request.app.state.settings
    key = f"generate:user:{user_id}"
    if not limiter.allow(
        key,
        limit=settings.rate_limit_generate_per_minute,
        window_seconds=60,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many generation requests. Please try again later.",
        )


def _map_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, ConversationNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    if isinstance(exc, OversizedImageError):
        return HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        )
    if isinstance(exc, (ValidationError, InvalidImageError)):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    if isinstance(exc, GenerationError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service temporarily unavailable",
        )
    raise exc


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_message(
    conversation_id: UUID,
    payload: MessageCreateRequest,
    db: DbSession,
    current_user: CurrentUser,
    service: GenerationSvc,
) -> MessageOut:
    try:
        _conversation, message = service.create_text_message(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
            content=payload.content,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from None

    return MessageOut(
        public_id=message.public_id,
        role=message.role.value if hasattr(message.role, "value") else str(message.role),
        content=message.content,
        message_type=(
            message.message_type.value
            if hasattr(message.message_type, "value")
            else str(message.message_type)
        ),
        image_path=None,
        status=message.status,
        ai_classification=message.ai_classification,
        created_at=message.created_at,
    )


@router.post("/{conversation_id}/generate", response_model=GenerationResponse)
async def generate(
    conversation_id: UUID,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    service: GenerationSvc,
    prompt: Annotated[str, Form()],
    image: Annotated[Optional[UploadFile], File()] = None,
) -> GenerationResponse:
    _rate_limit_generate(request, current_user.id)
    upload_bytes = None
    filename = None
    content_type = None
    if image is not None and image.filename:
        upload_bytes = await image.read()
        filename = image.filename
        content_type = image.content_type

    try:
        return await service.generate(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
            prompt=prompt,
            upload_bytes=upload_bytes,
            upload_filename=filename,
            upload_content_type=content_type,
            require_pending=False,
        )
    except Exception as exc:  # noqa: BLE001
        mapped = _map_errors(exc)
        raise mapped from None


@router.post("/{conversation_id}/follow-up", response_model=GenerationResponse)
async def follow_up(
    conversation_id: UUID,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    service: GenerationSvc,
    prompt: Annotated[str, Form()],
    image: Annotated[Optional[UploadFile], File()] = None,
) -> GenerationResponse:
    _rate_limit_generate(request, current_user.id)
    upload_bytes = None
    filename = None
    content_type = None
    if image is not None and image.filename:
        upload_bytes = await image.read()
        filename = image.filename
        content_type = image.content_type

    try:
        return await service.generate(
            db,
            user=current_user,
            conversation_public_id=conversation_id,
            prompt=prompt,
            upload_bytes=upload_bytes,
            upload_filename=filename,
            upload_content_type=content_type,
            require_pending=True,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from None
