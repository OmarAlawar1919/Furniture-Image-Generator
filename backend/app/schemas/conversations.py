"""Conversation and message API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreate(BaseModel):
    title: Optional[str] = Field(default="New Chat", max_length=255)


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_id: UUID
    role: str
    content: str
    message_type: str
    image_path: Optional[str] = None
    status: Optional[str] = None
    ai_classification: Optional[str] = None
    created_at: datetime
    # Optional asset linkage for authenticated image display (Phase 4)
    image_id: Optional[UUID] = None
    image_url: Optional[str] = None


class MessageListOut(BaseModel):
    conversation_id: UUID
    messages: List[MessageOut]
