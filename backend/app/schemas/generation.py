"""Generation API response schemas."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class GenerationResponse(BaseModel):
    status: str
    classification: Optional[str] = None
    assistant_message: str = ""
    conversation_id: UUID
    message_id: Optional[UUID] = None
    image_id: Optional[UUID] = None
    image_url: Optional[str] = None
    # Never contains raw exception text in production responses
    error: Optional[str] = None


class MessageCreateRequest(BaseModel):
    """Public message create — role is always forced to ``user`` server-side."""

    content: str = Field(min_length=1, max_length=4000)


class ReadyResponse(BaseModel):
    status: str
    models_ready: bool
    detail: Optional[str] = None
    device: Optional[str] = None
