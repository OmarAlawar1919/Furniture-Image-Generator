"""Stable Diffusion furniture image generation."""

from __future__ import annotations

from typing import Optional, Protocol

from PIL import Image

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.model_manager import ModelManager

logger = get_logger(__name__)


class ImageGeneratorPort(Protocol):
    def generate(self, prompt: str) -> Image.Image: ...


class ImageGenerationService:
    """Wraps Stable Diffusion v1.5 text-to-image generation."""

    def __init__(
        self,
        model_manager: Optional[ModelManager] = None,
        settings: Optional[Settings] = None,
        generator: Optional[ImageGeneratorPort] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._manager = model_manager
        self._generator_override = generator

    def generate_furniture_image(self, user_prompt: str) -> Image.Image:
        if self._generator_override is not None:
            return self._generator_override.generate(user_prompt)

        if self._manager is None:
            raise RuntimeError(
                "ImageGenerationService requires model_manager or generator override"
            )

        import torch

        pipe = self._manager.get_sd_pipeline()
        full_prompt = f"{user_prompt.strip()}, {self.settings.sd_system_style}"
        logger.info(
            "Generating furniture image (steps=%s, guidance=%s)",
            self.settings.sd_num_inference_steps,
            self.settings.sd_guidance_scale,
        )
        with torch.inference_mode():
            result = pipe(
                prompt=full_prompt,
                negative_prompt=self.settings.sd_negative_prompt,
                num_inference_steps=self.settings.sd_num_inference_steps,
                guidance_scale=self.settings.sd_guidance_scale,
            )
        image = result.images[0]
        logger.info("Furniture image generated")
        return image
