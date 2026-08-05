"""GPU/CPU inference gateway with concurrency control."""

from __future__ import annotations

import asyncio
from typing import Callable, Optional, TypeVar

from PIL import Image

from app.core.app_state import AppState
from app.core.logging import get_logger
from app.schemas.workflow import PendingState, WorkflowResult

logger = get_logger(__name__)

T = TypeVar("T")


class InferenceNotReadyError(RuntimeError):
    """Raised when AI models are not loaded / ready."""


class InferenceGateway:
    """Runs blocking AI workflow calls under an asyncio semaphore.

    Blocking work is offloaded with ``asyncio.to_thread`` so the event loop
    stays responsive. Default concurrency is 1 to avoid multi-user GPU OOM.
    """

    def __init__(self, state: AppState) -> None:
        self.state = state
        self._active = 0
        self.max_observed_concurrency = 0

    @property
    def workflow(self):
        if self.state.workflow is None or not self.state.models_ready:
            raise InferenceNotReadyError(
                self.state.models_error or "AI models are not ready"
            )
        return self.state.workflow

    async def run_workflow(
        self,
        *,
        prompt: str,
        uploaded_image: Optional[Image.Image] = None,
        latest_conversation_image: Optional[Image.Image] = None,
        pending_state: Optional[PendingState] = None,
    ) -> WorkflowResult:
        async with self.state.inference_semaphore:
            self._active += 1
            self.max_observed_concurrency = max(
                self.max_observed_concurrency, self._active
            )
            try:
                logger.info("Starting inference (active=%s)", self._active)
                return await asyncio.to_thread(
                    self.workflow.process,
                    prompt,
                    uploaded_image,
                    latest_conversation_image,
                    pending_state,
                )
            finally:
                self._active -= 1

    async def run_blocking(self, fn: Callable[..., T], *args, **kwargs) -> T:
        """Generic semaphore-protected blocking call (for tests / extras)."""
        async with self.state.inference_semaphore:
            self._active += 1
            self.max_observed_concurrency = max(
                self.max_observed_concurrency, self._active
            )
            try:
                return await asyncio.to_thread(fn, *args, **kwargs)
            finally:
                self._active -= 1
