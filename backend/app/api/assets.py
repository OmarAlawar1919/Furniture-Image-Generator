"""Protected asset download endpoint."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse

from app.api.dependencies import CurrentUser, DbSession
from app.repositories import conversation_repository as conv_repo
from app.services.storage_service import PathTraversalError, StorageService

router = APIRouter(prefix="/api/assets", tags=["assets"])


def _storage(request: Request) -> StorageService:
    storage = getattr(request.app.state, "storage", None)
    if storage is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage is not available",
        )
    return storage


@router.get("/{asset_id}")
def get_asset(
    asset_id: UUID,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
) -> FileResponse:
    """Return an image only if it belongs to the authenticated user."""
    asset = conv_repo.get_user_asset(
        db,
        asset_public_id=asset_id,
        user_id=current_user.id,
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found",
        )

    storage = _storage(request)
    try:
        path: Path = storage.resolve_safe(asset.file_path)
    except PathTraversalError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found",
        ) from None

    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found",
        )

    return FileResponse(
        path=path,
        media_type=asset.mime_type or "application/octet-stream",
        filename=path.name,
    )
