"""Image helpers (no Matplotlib / display logic)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional, Union

from PIL import Image


PathLike = Union[str, Path]


def load_image(source: Union[PathLike, bytes, Image.Image]) -> Image.Image:
    """Load a PIL image from a path, raw bytes, or pass-through an Image."""
    if isinstance(source, Image.Image):
        return source.convert("RGB")
    if isinstance(source, (bytes, bytearray)):
        return Image.open(io.BytesIO(source)).convert("RGB")
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {path}")
    return Image.open(path).convert("RGB")


def ensure_rgb(image: Optional[Image.Image]) -> Optional[Image.Image]:
    """Return an RGB copy of the image, or None."""
    if image is None:
        return None
    if image.mode == "RGB":
        return image
    return image.convert("RGB")


def image_to_png_bytes(image: Image.Image) -> bytes:
    """Encode a PIL image as PNG bytes (for APIs / storage later)."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
