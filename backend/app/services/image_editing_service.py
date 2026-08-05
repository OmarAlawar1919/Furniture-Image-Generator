"""Qwen-Image-Edit based furniture image editing / rearrangement."""

from __future__ import annotations

from typing import Optional, Protocol

from PIL import Image

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.model_manager import ModelManager
from app.utils.image_utils import ensure_rgb

logger = get_logger(__name__)


class ImageEditorPort(Protocol):
    def edit(self, image: Image.Image, prompt: str) -> Image.Image: ...


class ImageEditingService:
    """Wraps Qwen-Image-Edit-2509 (GGUF transformer + base pipeline)."""

    def __init__(
        self,
        model_manager: Optional[ModelManager] = None,
        settings: Optional[Settings] = None,
        editor: Optional[ImageEditorPort] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._manager = model_manager
        self._editor_override = editor

    def edit_furniture_image(self, image: Image.Image, edit_prompt: str) -> Image.Image:
        rgb = ensure_rgb(image)
        if rgb is None:
            raise ValueError("edit_furniture_image requires a valid PIL image")

        if self._editor_override is not None:
            return self._editor_override.edit(rgb, edit_prompt)

        if self._manager is None:
            raise RuntimeError(
                "ImageEditingService requires model_manager or editor override"
            )

        import torch

        pipe = self._manager.get_edit_pipeline()
        inputs = {
            "image": [rgb],
            "prompt": edit_prompt,
            "true_cfg_scale": self.settings.edit_true_cfg_scale,
            "negative_prompt": " ",
            "num_inference_steps": self.settings.edit_num_inference_steps,
            "guidance_scale": self.settings.edit_guidance_scale,
        }
        logger.info(
            "Editing image with Qwen-Image-Edit (steps=%s)",
            self.settings.edit_num_inference_steps,
        )
        with torch.inference_mode():
            try:
                output = pipe(**inputs)
            except TypeError:
                # Older QwenImageEditPipeline may expect a single image, not a list.
                inputs["image"] = rgb
                output = pipe(**inputs)
        edited = output.images[0]
        logger.info("Image edit completed")
        return edited
