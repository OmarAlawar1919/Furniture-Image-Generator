"""Stateless furniture assistant workflow.

Preserves notebook routing behavior while removing shared globals,
print()/input(), and Matplotlib display concerns.
"""

from __future__ import annotations

from typing import Optional

from PIL import Image

from app.core.logging import get_logger
from app.schemas.workflow import (
    ClassificationLabel,
    PendingState,
    WorkflowResult,
    WorkflowStatus,
)
from app.services.classification_service import ClassificationService
from app.services.image_editing_service import ImageEditingService
from app.services.image_generation_service import ImageGenerationService
from app.utils.image_utils import ensure_rgb

logger = get_logger(__name__)

NEED_IMAGE_MESSAGE = (
    "Please upload an image, or generate a new furniture image first "
    "(ask for a furniture piece)."
)
UNSUPPORTED_MESSAGE = (
    "I only handle furniture generation, rearrangement, or furniture image editing."
)


class FurnitureWorkflow:
    """Orchestrates classify → generate / edit flows without user session state.

    Pass conversation-scoped images and pending_state on each call::

        result = workflow.process(
            prompt=prompt,
            uploaded_image=uploaded_image,
            latest_conversation_image=latest_conversation_image,
            pending_state=pending_state,
        )
    """

    def __init__(
        self,
        classification: ClassificationService,
        generation: ImageGenerationService,
        editing: ImageEditingService,
    ) -> None:
        self.classification = classification
        self.generation = generation
        self.editing = editing

    def process(
        self,
        prompt: str,
        uploaded_image: Optional[Image.Image] = None,
        latest_conversation_image: Optional[Image.Image] = None,
        pending_state: Optional[PendingState] = None,
    ) -> WorkflowResult:
        """Main entry: new prompt or continuation of a pending interaction."""
        try:
            if pending_state is not None and pending_state.status in {
                WorkflowStatus.AWAITING_USER_DECISION,
                WorkflowStatus.AWAITING_REARRANGEMENT,
                WorkflowStatus.AWAITING_EDIT,
            }:
                return self._handle_pending(
                    prompt=prompt,
                    pending_state=pending_state,
                    uploaded_image=uploaded_image,
                    latest_conversation_image=latest_conversation_image,
                )
            return self._handle_new_prompt(
                prompt=prompt,
                uploaded_image=uploaded_image,
                latest_conversation_image=latest_conversation_image,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Workflow failed")
            return WorkflowResult(
                status=WorkflowStatus.ERROR,
                assistant_message="An internal error occurred while processing your request.",
                error="internal_error",
            )

    # ------------------------------------------------------------------
    # New prompts
    # ------------------------------------------------------------------

    def _handle_new_prompt(
        self,
        prompt: str,
        uploaded_image: Optional[Image.Image],
        latest_conversation_image: Optional[Image.Image],
    ) -> WorkflowResult:
        label = self.classification.classify_user_prompt(prompt)
        logger.info("Classified prompt as %s", label.value)

        if label == ClassificationLabel.NONE:
            return WorkflowResult(
                status=WorkflowStatus.UNSUPPORTED,
                classification=label,
                assistant_message=UNSUPPORTED_MESSAGE,
            )

        if label == ClassificationLabel.FURNITURE:
            return self._furniture_generation_flow(prompt)

        source, need_msg = self._resolve_source_image(
            uploaded_image=uploaded_image,
            latest_conversation_image=latest_conversation_image,
            pending_source=None,
        )
        if source is None:
            return WorkflowResult(
                status=WorkflowStatus.NEED_IMAGE,
                classification=label,
                assistant_message=need_msg or NEED_IMAGE_MESSAGE,
            )

        if label == ClassificationLabel.REARRANGEMENT:
            return self._rearrangement_flow(prompt, source)

        if label == ClassificationLabel.EDITING:
            return self._editing_flow(prompt, source)

        return WorkflowResult(
            status=WorkflowStatus.UNSUPPORTED,
            classification=label,
            assistant_message=UNSUPPORTED_MESSAGE,
        )

    def _furniture_generation_flow(self, prompt: str) -> WorkflowResult:
        ok, message = self.classification.check_furniture_prompt(prompt)
        if not ok:
            return WorkflowResult(
                status=WorkflowStatus.UNSUPPORTED,
                classification=ClassificationLabel.FURNITURE,
                assistant_message=message,
            )

        if self.classification.check_has_specifications(prompt):
            confirm = self.classification.generate_confirmation_message(with_specs=True)
            image = self.generation.generate_furniture_image(prompt)
            return WorkflowResult(
                status=WorkflowStatus.GENERATED,
                classification=ClassificationLabel.FURNITURE,
                assistant_message=confirm,
                image=image,
            )

        ask = self.classification.generate_ask_for_specs_message()
        pending = PendingState(
            status=WorkflowStatus.AWAITING_USER_DECISION,
            classification=ClassificationLabel.FURNITURE,
            original_prompt=prompt,
        )
        return WorkflowResult(
            status=WorkflowStatus.AWAITING_USER_DECISION,
            classification=ClassificationLabel.FURNITURE,
            assistant_message=ask,
            pending_state=pending,
        )

    def _rearrangement_flow(
        self, prompt: str, source: Image.Image
    ) -> WorkflowResult:
        if not self.classification.check_has_rearrangement(prompt):
            ask = self.classification.generate_ask_for_rearrangement_message()
            pending = PendingState(
                status=WorkflowStatus.AWAITING_REARRANGEMENT,
                classification=ClassificationLabel.REARRANGEMENT,
                original_prompt=prompt,
                source_image=source,
            )
            return WorkflowResult(
                status=WorkflowStatus.AWAITING_REARRANGEMENT,
                classification=ClassificationLabel.REARRANGEMENT,
                assistant_message=ask,
                pending_state=pending,
            )

        edited = self.editing.edit_furniture_image(source, prompt)
        return WorkflowResult(
            status=WorkflowStatus.EDITED,
            classification=ClassificationLabel.REARRANGEMENT,
            assistant_message="The rearrangement was applied to the image.",
            image=edited,
        )

    def _editing_flow(self, prompt: str, source: Image.Image) -> WorkflowResult:
        if not self.classification.check_has_edit_instruction(prompt):
            ask = self.classification.generate_ask_for_edit_message()
            pending = PendingState(
                status=WorkflowStatus.AWAITING_EDIT,
                classification=ClassificationLabel.EDITING,
                original_prompt=prompt,
                source_image=source,
            )
            return WorkflowResult(
                status=WorkflowStatus.AWAITING_EDIT,
                classification=ClassificationLabel.EDITING,
                assistant_message=ask,
                pending_state=pending,
            )

        edited = self.editing.edit_furniture_image(source, prompt)
        return WorkflowResult(
            status=WorkflowStatus.EDITED,
            classification=ClassificationLabel.EDITING,
            assistant_message="The furniture image edit was applied.",
            image=edited,
        )

    # ------------------------------------------------------------------
    # Pending follow-ups
    # ------------------------------------------------------------------

    def _handle_pending(
        self,
        prompt: str,
        pending_state: PendingState,
        uploaded_image: Optional[Image.Image],
        latest_conversation_image: Optional[Image.Image],
    ) -> WorkflowResult:
        if pending_state.status == WorkflowStatus.AWAITING_USER_DECISION:
            return self._handle_specs_followup(prompt, pending_state)

        if pending_state.status in {
            WorkflowStatus.AWAITING_REARRANGEMENT,
            WorkflowStatus.AWAITING_EDIT,
        }:
            return self._handle_edit_followup(
                prompt=prompt,
                pending_state=pending_state,
                uploaded_image=uploaded_image,
                latest_conversation_image=latest_conversation_image,
            )

        return WorkflowResult(
            status=WorkflowStatus.ERROR,
            assistant_message="No pending request matches this follow-up.",
            error=f"Unexpected pending status: {pending_state.status}",
        )

    def _handle_specs_followup(
        self, user_response: str, pending_state: PendingState
    ) -> WorkflowResult:
        original = pending_state.original_prompt or ""
        if self.classification.is_decline_response(user_response):
            confirm = self.classification.generate_confirmation_message(with_specs=False)
            image = self.generation.generate_furniture_image(original)
            return WorkflowResult(
                status=WorkflowStatus.GENERATED,
                classification=ClassificationLabel.FURNITURE,
                assistant_message=confirm,
                image=image,
            )

        ok, message = self.classification.check_furniture_prompt(user_response)
        if not ok:
            return WorkflowResult(
                status=WorkflowStatus.UNSUPPORTED,
                classification=ClassificationLabel.FURNITURE,
                assistant_message=message,
            )

        confirm = self.classification.generate_confirmation_message(with_specs=True)
        image = self.generation.generate_furniture_image(user_response)
        return WorkflowResult(
            status=WorkflowStatus.GENERATED,
            classification=ClassificationLabel.FURNITURE,
            assistant_message=confirm,
            image=image,
        )

    def _handle_edit_followup(
        self,
        prompt: str,
        pending_state: PendingState,
        uploaded_image: Optional[Image.Image],
        latest_conversation_image: Optional[Image.Image],
    ) -> WorkflowResult:
        source, need_msg = self._resolve_source_image(
            uploaded_image=uploaded_image,
            latest_conversation_image=latest_conversation_image,
            pending_source=pending_state.source_image,
        )
        if source is None:
            return WorkflowResult(
                status=WorkflowStatus.NEED_IMAGE,
                classification=pending_state.classification,
                assistant_message=need_msg or NEED_IMAGE_MESSAGE,
                pending_state=pending_state,
            )

        edited = self.editing.edit_furniture_image(source, prompt)
        label = pending_state.classification
        return WorkflowResult(
            status=WorkflowStatus.EDITED,
            classification=label,
            assistant_message="The image was updated with your instructions.",
            image=edited,
        )

    # ------------------------------------------------------------------
    # Image resolution (caller-provided only — no shared last_generated_image)
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_source_image(
        uploaded_image: Optional[Image.Image],
        latest_conversation_image: Optional[Image.Image],
        pending_source: Optional[Image.Image],
    ) -> tuple[Optional[Image.Image], Optional[str]]:
        """Prefer upload, then pending source, then conversation latest image."""
        if uploaded_image is not None:
            return ensure_rgb(uploaded_image), None
        if pending_source is not None:
            return ensure_rgb(pending_source), None
        if latest_conversation_image is not None:
            logger.info("No upload provided — using latest_conversation_image")
            return ensure_rgb(latest_conversation_image), None
        return None, NEED_IMAGE_MESSAGE
