"""Application runtime state held on ``app.state`` (not per-user)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.config import Settings
from app.services.furniture_workflow import FurnitureWorkflow
from app.services.model_manager import ModelManager
from app.services.storage_service import StorageService


@dataclass
class AppState:
    """Process-wide services. Never store conversation or user images here."""

    settings: Settings
    storage: StorageService
    inference_semaphore: asyncio.Semaphore
    workflow: Optional[FurnitureWorkflow] = None
    model_manager: Optional[ModelManager] = None
    models_ready: bool = False
    models_error: Optional[str] = None
    # Instantiation counter for tests (ModelManager created at most once per process)
    model_manager_init_count: int = 0
    extra: dict[str, Any] = field(default_factory=dict)
