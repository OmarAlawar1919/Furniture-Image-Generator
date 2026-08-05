"""Secure on-disk image storage under ``storage/users/{user_uuid}/...``."""

from __future__ import annotations

import io
import uuid
from pathlib import Path
from typing import BinaryIO, Optional, Set, Tuple

from PIL import Image, UnidentifiedImageError

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

ALLOWED_EXTENSIONS: Set[str] = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_MIME: Set[str] = {"image/png", "image/jpeg", "image/jpg", "image/webp"}
FORMAT_TO_EXT = {
    "PNG": ".png",
    "JPEG": ".jpg",
    "WEBP": ".webp",
}
MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class StorageError(Exception):
    """Base storage failure."""


class InvalidImageError(StorageError):
    pass


class OversizedImageError(StorageError):
    pass


class PathTraversalError(StorageError):
    pass


class StorageService:
    """User-scoped filesystem storage with UUID filenames and path confinement."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.root = Path(self.settings.storage_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def user_root(self, user_public_id: uuid.UUID) -> Path:
        path = (self.root / "users" / str(user_public_id)).resolve()
        self._assert_inside_root(path)
        path.mkdir(parents=True, exist_ok=True)
        (path / "uploads").mkdir(exist_ok=True)
        (path / "generated").mkdir(exist_ok=True)
        return path

    def _assert_inside_root(self, path: Path) -> None:
        try:
            path.resolve().relative_to(self.root)
        except ValueError as exc:
            raise PathTraversalError("Path escapes storage root") from exc

    def resolve_safe(self, relative_or_absolute: str) -> Path:
        """Resolve a stored path and ensure it stays under ``storage_root``."""
        candidate = Path(relative_or_absolute)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve()
        self._assert_inside_root(resolved)
        return resolved

    def to_relative(self, path: Path) -> str:
        resolved = path.resolve()
        self._assert_inside_root(resolved)
        return str(resolved.relative_to(self.root)).replace("\\", "/")

    def validate_and_load_upload(
        self,
        *,
        data: bytes,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Tuple[Image.Image, str, str]:
        """Validate upload bytes; return ``(image, extension, mime_type)``."""
        if len(data) > self.settings.max_upload_bytes:
            raise OversizedImageError(
                f"Upload exceeds maximum size of {self.settings.max_upload_bytes} bytes"
            )
        if not data:
            raise InvalidImageError("Empty upload")

        if content_type:
            normalized = content_type.split(";")[0].strip().lower()
            if normalized and normalized not in ALLOWED_MIME and normalized != "application/octet-stream":
                raise InvalidImageError(f"Unsupported MIME type: {content_type}")

        if filename:
            ext = Path(filename).suffix.lower()
            if ext and ext not in ALLOWED_EXTENSIONS:
                raise InvalidImageError(f"Unsupported file extension: {ext}")

        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except UnidentifiedImageError as exc:
            raise InvalidImageError("File is not a valid image") from exc
        except OSError as exc:
            raise InvalidImageError("Unable to read image") from exc

        fmt = (image.format or "").upper()
        if fmt not in FORMAT_TO_EXT:
            raise InvalidImageError(f"Unsupported image format: {image.format}")

        ext = FORMAT_TO_EXT[fmt]
        mime = MIME_BY_EXT[ext]

        # Reject MIME spoofing when a specific image Content-Type was claimed
        if content_type:
            normalized = content_type.split(";")[0].strip().lower()
            if normalized in ALLOWED_MIME and normalized not in {mime, "image/jpg"}:
                # image/jpg is an alias of image/jpeg
                if not (normalized == "image/jpg" and mime == "image/jpeg"):
                    raise InvalidImageError(
                        "Declared MIME type does not match image content"
                    )

        return image.convert("RGB"), ext, mime

    def save_upload(
        self,
        *,
        user_public_id: uuid.UUID,
        data: bytes,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> Tuple[Image.Image, str, str]:
        """Validate and persist an upload. Returns ``(image, relative_path, mime)``."""
        image, ext, mime = self.validate_and_load_upload(
            data=data, filename=filename, content_type=content_type
        )
        rel = self._write_image(user_public_id, image, folder="uploads", ext=ext)
        return image, rel, mime

    def save_generated(
        self,
        *,
        user_public_id: uuid.UUID,
        image: Image.Image,
        ext: str = ".png",
        mime: str = "image/png",
    ) -> str:
        """Persist a generated/edited image; return relative path from storage root."""
        if ext not in ALLOWED_EXTENSIONS:
            ext = ".png"
            mime = "image/png"
        return self._write_image(user_public_id, image, folder="generated", ext=ext)

    def _write_image(
        self,
        user_public_id: uuid.UUID,
        image: Image.Image,
        *,
        folder: str,
        ext: str,
    ) -> str:
        user_dir = self.user_root(user_public_id)
        target_dir = (user_dir / folder).resolve()
        self._assert_inside_root(target_dir)
        name = f"{uuid.uuid4().hex}{ext}"
        path = (target_dir / name).resolve()
        self._assert_inside_root(path)
        save_format = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}[ext]
        rgb = image.convert("RGB") if save_format != "PNG" else image
        try:
            rgb.save(path, format=save_format)
        except Exception:
            if path.exists():
                path.unlink(missing_ok=True)
            raise
        return self.to_relative(path)

    def load_image(self, relative_path: str) -> Image.Image:
        path = self.resolve_safe(relative_path)
        if not path.is_file():
            raise FileNotFoundError(relative_path)
        with Image.open(path) as img:
            return img.convert("RGB")

    def delete_if_exists(self, relative_path: Optional[str]) -> None:
        if not relative_path:
            return
        try:
            path = self.resolve_safe(relative_path)
            if path.is_file():
                path.unlink()
        except (StorageError, OSError) as exc:
            logger.warning("Failed to delete file %s: %s", relative_path, exc)
