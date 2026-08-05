"""Structured workflow request/response types.

These replace notebook dicts + print()/input() UX with typed return objects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional

from PIL import Image


class WorkflowStatus(str, Enum):
    GENERATED = "generated"
    EDITED = "edited"
    AWAITING_USER_DECISION = "awaiting_user_decision"
    AWAITING_REARRANGEMENT = "awaiting_rearrangement"
    AWAITING_EDIT = "awaiting_edit"
    NEED_IMAGE = "need_image"
    UNSUPPORTED = "unsupported"
    ERROR = "error"


class ClassificationLabel(str, Enum):
    FURNITURE = "furniture"
    REARRANGEMENT = "rearrangement"
    EDITING = "editing a furniture Image"
    NONE = "none of them"


@dataclass
class PendingState:
    """Caller-owned continuation state (not stored inside AI services).

    `source_image` may be set for rearrange/edit awaits so the caller can
    pass it back on follow-up. Persistence is out of scope for Phase 1.
    """

    status: WorkflowStatus
    classification: Optional[ClassificationLabel] = None
    original_prompt: Optional[str] = None
    source_image: Optional[Image.Image] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> Dict[str, Any]:
        """Serialize without embedding the PIL image bytes."""
        return {
            "status": self.status.value,
            "classification": (
                self.classification.value if self.classification else None
            ),
            "original_prompt": self.original_prompt,
            "has_source_image": self.source_image is not None,
            "extra": dict(self.extra),
        }


@dataclass
class WorkflowResult:
    """Structured workflow output returned to API/UI layers."""

    status: WorkflowStatus
    classification: Optional[ClassificationLabel] = None
    assistant_message: str = ""
    image: Optional[Image.Image] = None
    pending_state: Optional[PendingState] = None
    error: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_image: bool = False) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "status": self.status.value,
            "classification": (
                self.classification.value if self.classification else None
            ),
            "assistant_message": self.assistant_message,
            "image": self.image if include_image else (
                "<PIL.Image>" if self.image is not None else None
            ),
            "pending_state": (
                self.pending_state.to_public_dict()
                if self.pending_state is not None
                else None
            ),
            "error": self.error,
            "meta": dict(self.meta),
        }
        return payload
