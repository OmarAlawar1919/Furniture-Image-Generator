"""FastAPI application entrypoint (Phase 5 hardened).

GPU / workers note
------------------
Run a **single** Uvicorn worker for GPU deployments, e.g.::

    uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1

Multiple workers each load their own ModelManager copy and can duplicate VRAM
usage (N workers ≈ N× model memory). Prefer one worker plus the in-process
``asyncio.Semaphore`` for inference concurrency control.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import assets as assets_router
from app.api import auth as auth_router
from app.api import conversations as conversations_router
from app.api import generation as generation_router
from app.core.app_state import AppState
from app.core.config import Settings, get_settings
from app.core.logging import get_logger, setup_logging
from app.db.session import get_engine
from app.schemas.generation import ReadyResponse
from app.services.factory import build_furniture_workflow
from app.services.furniture_workflow import FurnitureWorkflow
from app.services.generation_service import GenerationService
from app.services.inference_gateway import InferenceGateway
from app.services.model_manager import ModelLoadError, ModelManager
from app.services.storage_service import StorageService

logger = get_logger(__name__)


def _warm_load(manager: ModelManager) -> None:
    """Eagerly load primary models once at startup."""
    manager.get_classifier()
    manager.get_qwen_text()
    manager.get_sd_pipeline()
    try:
        manager.get_edit_pipeline()
    except ModelLoadError as exc:
        logger.warning(
            "Qwen-Image-Edit failed to load; rearrange/edit may be unavailable: %s",
            exc,
        )


def _init_ai(state: AppState, settings: Settings) -> None:
    """Load ModelManager + workflow into app state (once per process)."""
    if not settings.load_ai_models:
        state.models_ready = False
        state.models_error = "AI models not loaded (LOAD_AI_MODELS=false)"
        logger.info(state.models_error)
        return

    try:
        manager = ModelManager(settings=settings)
        state.model_manager_init_count += 1
        state.model_manager = manager
        if settings.warm_load_models:
            _warm_load(manager)
        state.workflow = build_furniture_workflow(
            settings=settings, model_manager=manager
        )
        state.models_ready = True
        state.models_error = None
        logger.info(
            "AI models ready (device=%s, dtype=%s)",
            manager.device,
            manager.dtype,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("AI model initialization failed")
        state.models_ready = False
        state.models_error = "AI model initialization failed"
        if settings.debug:
            state.models_error = f"AI model initialization failed: {exc}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    setup_logging(settings.log_level)
    get_engine(settings)

    if app.state.workflow is None:
        _init_ai(app.state, settings)
    else:
        app.state.models_ready = True
        app.state.models_error = None
        logger.info("Using injected FurnitureWorkflow (tests / overrides)")

    app.state.generation_service = GenerationService(
        storage=app.state.storage,
        gateway=InferenceGateway(app.state),
        settings=settings,
    )
    yield
    if app.state.model_manager is not None:
        app.state.model_manager.unload_all()


def create_app(
    *,
    settings: Optional[Settings] = None,
    workflow: Optional[FurnitureWorkflow] = None,
    storage: Optional[StorageService] = None,
) -> FastAPI:
    """Create the FastAPI app.

    Pass ``workflow=`` in tests to inject a mocked AI pipeline without loading
    real models. Production uses lifespan + ModelManager.
    """
    cfg = settings or get_settings()
    app = FastAPI(
        title=cfg.app_name,
        lifespan=lifespan,
    )

    origins = cfg.cors_origin_list
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    storage_svc = storage or StorageService(cfg)
    app.state.settings = cfg
    app.state.storage = storage_svc
    app.state.inference_semaphore = asyncio.Semaphore(cfg.inference_concurrency)
    app.state.workflow = workflow
    app.state.model_manager = None
    app.state.models_ready = False
    app.state.models_error = None
    app.state.model_manager_init_count = 0
    app.state.generation_service = None
    app.state.app_state = AppState(
        settings=cfg,
        storage=storage_svc,
        inference_semaphore=app.state.inference_semaphore,
        workflow=workflow,
    )

    app.include_router(auth_router.router)
    app.include_router(conversations_router.router)
    app.include_router(generation_router.router)
    app.include_router(assets_router.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", response_model=ReadyResponse)
    def ready(request: Request, response: Response) -> ReadyResponse:
        models_ready = bool(getattr(request.app.state, "models_ready", False))
        detail = getattr(request.app.state, "models_error", None)
        device = None
        manager = getattr(request.app.state, "model_manager", None)
        if manager is not None:
            try:
                device = manager.device
            except Exception:  # noqa: BLE001
                device = None
        if not models_ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return ReadyResponse(
                status="not_ready",
                models_ready=False,
                detail=detail or "Models not ready",
                device=device,
            )
        return ReadyResponse(
            status="ready",
            models_ready=True,
            detail=None,
            device=device,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        # Avoid dumping full body internals; keep FastAPI-style detail list
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": exc.errors()},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s", request.url.path)
        detail = "Internal server error"
        if cfg.debug:
            detail = f"Internal server error: {exc}"
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": detail},
        )

    return app


# Default ASGI app for uvicorn. Prefer --workers 1 on GPU hosts.
# Requires a non-placeholder JWT_SECRET_KEY in the environment / .env.
app = create_app()
