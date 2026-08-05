"""Convenience factory for wiring real (non-test) services.

Usage (later phases / scripts)::

    from app.services.factory import build_furniture_workflow
    workflow = build_furniture_workflow()
    result = workflow.process(prompt="a wooden chair")
"""

from __future__ import annotations

from typing import Optional

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.services.classification_service import ClassificationService
from app.services.furniture_workflow import FurnitureWorkflow
from app.services.image_editing_service import ImageEditingService
from app.services.image_generation_service import ImageGenerationService
from app.services.model_manager import ModelManager


def build_furniture_workflow(
    settings: Optional[Settings] = None,
    model_manager: Optional[ModelManager] = None,
) -> FurnitureWorkflow:
    """Build a production workflow with a shared ModelManager."""
    cfg = settings or get_settings()
    setup_logging(cfg.log_level)
    manager = model_manager or ModelManager(settings=cfg)
    classification = ClassificationService(model_manager=manager, settings=cfg)
    generation = ImageGenerationService(model_manager=manager, settings=cfg)
    editing = ImageEditingService(model_manager=manager, settings=cfg)
    return FurnitureWorkflow(classification, generation, editing)
