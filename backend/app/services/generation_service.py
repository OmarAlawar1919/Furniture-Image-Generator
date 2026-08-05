"""Generation / follow-up orchestration: DB + storage + AI workflow."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from PIL import Image
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models.conversation import Conversation
from app.db.models.user import User
from app.repositories import conversation_repository as conv_repo
from app.schemas.generation import GenerationResponse
from app.schemas.workflow import (
    ClassificationLabel,
    PendingState,
    WorkflowResult,
    WorkflowStatus,
)
from app.services.inference_gateway import InferenceGateway, InferenceNotReadyError
from app.services.storage_service import (
    InvalidImageError,
    OversizedImageError,
    StorageService,
)
from app.services.conversation_service import ConversationNotFoundError

logger = get_logger(__name__)

DEFAULT_TITLE = "New Chat"
UNSUPPORTED_FRIENDLY = (
    "This app supports furniture image generation, furniture image editing, "
    "and furniture rearrangement only."
)


class GenerationError(Exception):
    """Base generation failure for API mapping."""


class ValidationError(GenerationError):
    pass


def _make_title(prompt: str) -> str:
    cleaned = " ".join(prompt.strip().split())
    if len(cleaned) <= 48:
        return cleaned or DEFAULT_TITLE
    return cleaned[:45].rstrip() + "..."


def _pending_from_db(
    row,
    storage: StorageService,
) -> Optional[PendingState]:
    if row is None:
        return None
    try:
        status = WorkflowStatus(row.workflow_type)
    except ValueError:
        status = WorkflowStatus.AWAITING_USER_DECISION

    classification = None
    if row.state_json and row.state_json.get("classification"):
        try:
            classification = ClassificationLabel(row.state_json["classification"])
        except ValueError:
            classification = None

    source_image = None
    if row.source_image_path:
        try:
            source_image = storage.load_image(row.source_image_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not load pending source image: %s", exc)

    return PendingState(
        status=status,
        classification=classification,
        original_prompt=row.original_prompt,
        source_image=source_image,
        extra=dict(row.state_json or {}),
    )


class GenerationService:
    def __init__(
        self,
        *,
        storage: StorageService,
        gateway: InferenceGateway,
        settings: Optional[Settings] = None,
    ) -> None:
        self.storage = storage
        self.gateway = gateway
        self.settings = settings or get_settings()

    def _get_owned_conversation(
        self,
        db: Session,
        *,
        user: User,
        conversation_public_id: UUID,
    ) -> Conversation:
        conversation = conv_repo.get_user_conversation(
            db,
            conversation_public_id=conversation_public_id,
            user_id=user.id,
        )
        if conversation is None:
            raise ConversationNotFoundError()
        return conversation

    def _validate_prompt(self, prompt: str) -> str:
        text = (prompt or "").strip()
        if len(text) < self.settings.prompt_min_length:
            raise ValidationError("Prompt is required")
        if len(text) > self.settings.prompt_max_length:
            raise ValidationError(
                f"Prompt must be at most {self.settings.prompt_max_length} characters"
            )
        return text

    def _maybe_set_title(self, db: Session, conversation: Conversation, prompt: str) -> None:
        if conversation.title and conversation.title != DEFAULT_TITLE:
            return
        user_msg_count = conv_repo.count_user_messages(db, conversation_id=conversation.id)
        # Called before adding the new message: 0 means this is the first user message
        if user_msg_count == 0:
            conversation.title = _make_title(prompt)

    def _load_latest_image(
        self,
        db: Session,
        *,
        user: User,
        conversation: Conversation,
    ) -> Optional[Image.Image]:
        asset = conv_repo.get_latest_conversation_asset(
            db, user_id=user.id, conversation_id=conversation.id
        )
        if asset is None:
            return None
        try:
            return self.storage.load_image(asset.file_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to load latest conversation image: %s", exc)
            return None

    async def generate(
        self,
        db: Session,
        *,
        user: User,
        conversation_public_id: UUID,
        prompt: str,
        upload_bytes: Optional[bytes] = None,
        upload_filename: Optional[str] = None,
        upload_content_type: Optional[str] = None,
        require_pending: bool = False,
    ) -> GenerationResponse:
        """Run generate or follow-up for an owned conversation."""
        conversation = self._get_owned_conversation(
            db, user=user, conversation_public_id=conversation_public_id
        )
        prompt = self._validate_prompt(prompt)

        pending_row = conv_repo.get_pending_for_conversation(
            db, conversation=conversation, user_id=user.id
        )
        if require_pending and pending_row is None:
            raise ValidationError("No pending workflow to continue for this conversation")

        uploaded_image: Optional[Image.Image] = None
        upload_rel: Optional[str] = None
        written_files: list[str] = []

        try:
            if upload_bytes is not None:
                uploaded_image, upload_rel, _mime = self.storage.save_upload(
                    user_public_id=user.public_id,
                    data=upload_bytes,
                    filename=upload_filename,
                    content_type=upload_content_type,
                )
                written_files.append(upload_rel)

            self._maybe_set_title(db, conversation, prompt)

            user_message = conv_repo.add_message(
                db,
                conversation=conversation,
                role="user",
                content=prompt,
                message_type="text_and_image" if upload_rel else "text",
                image_path=upload_rel,
            )

            pending_state = _pending_from_db(pending_row, self.storage)
            latest_image = self._load_latest_image(
                db, user=user, conversation=conversation
            )

            try:
                result = await self.gateway.run_workflow(
                    prompt=prompt,
                    uploaded_image=uploaded_image,
                    latest_conversation_image=latest_image,
                    pending_state=pending_state,
                )
            except InferenceNotReadyError as exc:
                raise GenerationError(str(exc)) from exc

            response = await self._persist_result(
                db,
                user=user,
                conversation=conversation,
                result=result,
                written_files=written_files,
            )
            db.commit()
            return response
        except Exception:
            db.rollback()
            for path in written_files:
                self.storage.delete_if_exists(path)
            raise

    async def _persist_result(
        self,
        db: Session,
        *,
        user: User,
        conversation: Conversation,
        result: WorkflowResult,
        written_files: list[str],
    ) -> GenerationResponse:
        status = result.status
        classification_value = (
            result.classification.value if result.classification else None
        )

        assistant_text = result.assistant_message or ""
        if status == WorkflowStatus.UNSUPPORTED and not assistant_text:
            assistant_text = UNSUPPORTED_FRIENDLY
        if status == WorkflowStatus.UNSUPPORTED:
            assistant_text = UNSUPPORTED_FRIENDLY

        message_type = "text"
        image_path: Optional[str] = None
        asset_id: Optional[UUID] = None
        image_url: Optional[str] = None
        assistant_message = None

        # Persist assistant message
        if result.image is not None and status in {
            WorkflowStatus.GENERATED,
            WorkflowStatus.EDITED,
        }:
            message_type = "text_and_image"
            rel = self.storage.save_generated(
                user_public_id=user.public_id,
                image=result.image,
            )
            written_files.append(rel)
            image_path = rel

        assistant_message = conv_repo.add_message(
            db,
            conversation=conversation,
            role="assistant",
            content=assistant_text,
            message_type=message_type,
            image_path=image_path,
            status=status.value,
            ai_classification=classification_value,
        )

        if image_path is not None:
            asset_type = "edited" if status == WorkflowStatus.EDITED else "generated"
            asset = conv_repo.create_asset(
                db,
                user_id=user.id,
                conversation_id=conversation.id,
                message_id=assistant_message.id,
                asset_type=asset_type,
                file_path=image_path,
                mime_type="image/png",
            )
            asset_id = asset.public_id
            image_url = f"/api/assets/{asset.public_id}"

        # Pending state handling
        awaiting = {
            WorkflowStatus.AWAITING_USER_DECISION,
            WorkflowStatus.AWAITING_REARRANGEMENT,
            WorkflowStatus.AWAITING_EDIT,
            WorkflowStatus.NEED_IMAGE,
        }
        if status in awaiting and result.pending_state is not None:
            source_path = None
            ps = result.pending_state
            if ps.source_image is not None:
                source_path = self.storage.save_generated(
                    user_public_id=user.public_id,
                    image=ps.source_image,
                )
                written_files.append(source_path)
            conv_repo.upsert_pending_state(
                db,
                user_id=user.id,
                conversation=conversation,
                workflow_type=status.value,
                original_prompt=ps.original_prompt,
                source_image_path=source_path,
                state_json={
                    "classification": classification_value,
                    **(ps.extra or {}),
                },
            )
        elif status == WorkflowStatus.NEED_IMAGE:
            # need_image may have no pending_state object — still record it
            conv_repo.upsert_pending_state(
                db,
                user_id=user.id,
                conversation=conversation,
                workflow_type=status.value,
                original_prompt=None,
                source_image_path=None,
                state_json={"classification": classification_value},
            )
        else:
            # Terminal statuses clear pending
            conv_repo.clear_pending_state(
                db, conversation=conversation, user_id=user.id
            )

        return GenerationResponse(
            status=status.value,
            classification=classification_value,
            assistant_message=assistant_text,
            conversation_id=conversation.public_id,
            message_id=assistant_message.public_id,
            image_id=asset_id,
            image_url=image_url,
            error="internal_error" if status == WorkflowStatus.ERROR else None,
        )

    def create_text_message(
        self,
        db: Session,
        *,
        user: User,
        conversation_public_id: UUID,
        content: str,
    ):
        conversation = self._get_owned_conversation(
            db, user=user, conversation_public_id=conversation_public_id
        )
        text = self._validate_prompt(content)
        self._maybe_set_title(db, conversation, text)
        message = conv_repo.add_message(
            db,
            conversation=conversation,
            role="user",
            content=text,
            message_type="text",
        )
        db.commit()
        db.refresh(message)
        return conversation, message
