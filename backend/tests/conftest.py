"""Shared fixtures for Phase 1–3 tests (mocked AI; no real model loads)."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import List, Optional

# Configure test settings before app Settings are cached
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "60"
os.environ["LOAD_AI_MODELS"] = "false"
os.environ["WARM_LOAD_MODELS"] = "false"
os.environ["INFERENCE_CONCURRENCY"] = "1"
os.environ["RATE_LIMIT_LOGIN_PER_MINUTE"] = "1000"
os.environ["RATE_LIMIT_SIGNUP_PER_MINUTE"] = "1000"
os.environ["RATE_LIMIT_GENERATE_PER_MINUTE"] = "1000"
os.environ["ALLOW_INSECURE_JWT_DEFAULT"] = "false"

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.db.base import Base
from app.db.session import get_db, reset_db_state
from app.main import create_app
from app.schemas.workflow import (
    ClassificationLabel,
    PendingState,
    WorkflowResult,
    WorkflowStatus,
)
from app.services.classification_service import ClassificationService
from app.services.furniture_workflow import FurnitureWorkflow
from app.services.image_editing_service import ImageEditingService
from app.services.image_generation_service import ImageGenerationService
from app.services.storage_service import StorageService


# ---------------------------------------------------------------------------
# Phase 1 fakes
# ---------------------------------------------------------------------------


class FakeClassifier:
    def __init__(self, label: str = "furniture", score: float = 0.95) -> None:
        self.label = label
        self.score = score
        self.calls: List[tuple] = []

    def __call__(self, prompt: str, labels: List[str]):
        self.calls.append((prompt, tuple(labels)))
        if self.label in labels:
            ordered = [self.label] + [x for x in labels if x != self.label]
        else:
            ordered = list(labels)
        scores = [self.score] + [
            max(0.01, (1.0 - self.score) / max(1, len(labels) - 1))
        ] * (len(labels) - 1)
        return {"labels": ordered, "scores": scores[: len(labels)]}


class FakeQwen:
    def __init__(
        self, yes: bool = True, message: str = "Please provide more details."
    ) -> None:
        self.yes = yes
        self.message = message
        self.calls: List[tuple] = []

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_new_tokens: int = 150,
        deterministic: bool = False,
    ) -> str:
        self.calls.append((system_prompt, user_prompt, max_new_tokens, deterministic))
        if "EXACTLY one word: YES or NO" in system_prompt:
            return "YES" if self.yes else "NO"
        return self.message


class FakeGenerator:
    def __init__(self, color: tuple = (10, 20, 30)) -> None:
        self.color = color
        self.prompts: List[str] = []

    def generate(self, prompt: str) -> Image.Image:
        self.prompts.append(prompt)
        return Image.new("RGB", (64, 64), color=self.color)


class FakeEditor:
    def __init__(self, color: tuple = (200, 100, 50)) -> None:
        self.color = color
        self.calls: List[tuple] = []

    def edit(self, image: Image.Image, prompt: str) -> Image.Image:
        self.calls.append((image.size, prompt))
        return Image.new("RGB", image.size, color=self.color)


@pytest.fixture
def sample_image() -> Image.Image:
    return Image.new("RGB", (32, 32), color=(1, 2, 3))


def build_workflow(
    *,
    classify_label: str = "furniture",
    classify_score: float = 0.95,
    qwen_yes: bool = True,
    qwen_message: str = "Assistant message.",
) -> tuple[FurnitureWorkflow, FakeClassifier, FakeQwen, FakeGenerator, FakeEditor]:
    classifier = FakeClassifier(label=classify_label, score=classify_score)
    qwen = FakeQwen(yes=qwen_yes, message=qwen_message)
    generator = FakeGenerator()
    editor = FakeEditor()
    classification = ClassificationService(classifier=classifier, qwen_chat=qwen)
    generation = ImageGenerationService(generator=generator)
    editing = ImageEditingService(editor=editor)
    workflow = FurnitureWorkflow(classification, generation, editing)
    return workflow, classifier, qwen, generator, editor


# ---------------------------------------------------------------------------
# Phase 3 scripted AI workflow (no real models)
# ---------------------------------------------------------------------------


class ScriptedWorkflow:
    """Deterministic workflow for API tests. Tracks concurrency."""

    def __init__(self, delay_seconds: float = 0.0) -> None:
        self.delay_seconds = delay_seconds
        self.calls = 0
        self._active = 0
        self.max_active = 0
        self._lock = threading.Lock()
        self.last_kwargs: dict = {}

    def process(
        self,
        prompt: str,
        uploaded_image: Optional[Image.Image] = None,
        latest_conversation_image: Optional[Image.Image] = None,
        pending_state: Optional[PendingState] = None,
    ) -> WorkflowResult:
        with self._lock:
            self.calls += 1
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        self.last_kwargs = {
            "prompt": prompt,
            "uploaded_image": uploaded_image,
            "latest_conversation_image": latest_conversation_image,
            "pending_state": pending_state,
        }
        try:
            if self.delay_seconds:
                time.sleep(self.delay_seconds)
            return self._decide(
                prompt, uploaded_image, latest_conversation_image, pending_state
            )
        finally:
            with self._lock:
                self._active -= 1

    def _decide(
        self,
        prompt: str,
        uploaded_image: Optional[Image.Image],
        latest_conversation_image: Optional[Image.Image],
        pending_state: Optional[PendingState],
    ) -> WorkflowResult:
        text = prompt.lower()

        if pending_state is not None and pending_state.status in {
            WorkflowStatus.AWAITING_USER_DECISION,
            WorkflowStatus.AWAITING_REARRANGEMENT,
            WorkflowStatus.AWAITING_EDIT,
        }:
            if pending_state.status == WorkflowStatus.AWAITING_USER_DECISION:
                img = Image.new("RGB", (32, 32), color=(11, 22, 33))
                return WorkflowResult(
                    status=WorkflowStatus.GENERATED,
                    classification=ClassificationLabel.FURNITURE,
                    assistant_message="Follow-up generation complete.",
                    image=img,
                )
            source = (
                uploaded_image
                or pending_state.source_image
                or latest_conversation_image
            )
            if source is None:
                return WorkflowResult(
                    status=WorkflowStatus.NEED_IMAGE,
                    classification=pending_state.classification,
                    assistant_message="Need an image to continue.",
                )
            return WorkflowResult(
                status=WorkflowStatus.EDITED,
                classification=pending_state.classification,
                assistant_message="Follow-up edit complete.",
                image=Image.new("RGB", source.size, color=(44, 55, 66)),
            )

        if "unsupported" in text or "poem" in text or "weather" in text:
            return WorkflowResult(
                status=WorkflowStatus.UNSUPPORTED,
                classification=ClassificationLabel.NONE,
                assistant_message="Unsupported.",
            )

        if "rearrange" in text or "move the" in text:
            source = uploaded_image or latest_conversation_image
            if source is None:
                return WorkflowResult(
                    status=WorkflowStatus.NEED_IMAGE,
                    classification=ClassificationLabel.REARRANGEMENT,
                    assistant_message="Please upload or generate an image first.",
                )
            if "vague" in text or text.strip() == "rearrange the furniture":
                return WorkflowResult(
                    status=WorkflowStatus.AWAITING_REARRANGEMENT,
                    classification=ClassificationLabel.REARRANGEMENT,
                    assistant_message="Please describe the exact rearrangement.",
                    pending_state=PendingState(
                        status=WorkflowStatus.AWAITING_REARRANGEMENT,
                        classification=ClassificationLabel.REARRANGEMENT,
                        original_prompt=prompt,
                        source_image=source,
                    ),
                )
            return WorkflowResult(
                status=WorkflowStatus.EDITED,
                classification=ClassificationLabel.REARRANGEMENT,
                assistant_message="Rearrangement applied.",
                image=Image.new("RGB", source.size, color=(70, 80, 90)),
            )

        if "edit" in text or "change the" in text or "recolor" in text:
            source = uploaded_image or latest_conversation_image
            if source is None:
                return WorkflowResult(
                    status=WorkflowStatus.NEED_IMAGE,
                    classification=ClassificationLabel.EDITING,
                    assistant_message="Please upload or generate an image first.",
                )
            if "vague" in text or text.strip() == "edit this furniture image":
                return WorkflowResult(
                    status=WorkflowStatus.AWAITING_EDIT,
                    classification=ClassificationLabel.EDITING,
                    assistant_message="Please describe the exact edit you want.",
                    pending_state=PendingState(
                        status=WorkflowStatus.AWAITING_EDIT,
                        classification=ClassificationLabel.EDITING,
                        original_prompt=prompt,
                        source_image=source,
                    ),
                )
            return WorkflowResult(
                status=WorkflowStatus.EDITED,
                classification=ClassificationLabel.EDITING,
                assistant_message="Edit applied.",
                image=Image.new("RGB", source.size, color=(120, 40, 40)),
            )

        if "simple chair" in text or "create an image of a chair" in text:
            return WorkflowResult(
                status=WorkflowStatus.AWAITING_USER_DECISION,
                classification=ClassificationLabel.FURNITURE,
                assistant_message="Would you like to add material or color details?",
                pending_state=PendingState(
                    status=WorkflowStatus.AWAITING_USER_DECISION,
                    classification=ClassificationLabel.FURNITURE,
                    original_prompt=prompt,
                ),
            )

        # Default: successful furniture generation
        return WorkflowResult(
            status=WorkflowStatus.GENERATED,
            classification=ClassificationLabel.FURNITURE,
            assistant_message="Your image has been generated.",
            image=Image.new("RGB", (48, 48), color=(1, 2, 3)),
        )


@pytest.fixture()
def tmp_storage(tmp_path: Path) -> StorageService:
    get_settings.cache_clear()
    settings = Settings(
        database_url="sqlite:///:memory:",
        jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
        load_ai_models=False,
        storage_root=str(tmp_path / "storage"),
        max_upload_bytes=100_000,
        inference_concurrency=1,
        rate_limit_login_per_minute=1000,
        rate_limit_signup_per_minute=1000,
        rate_limit_generate_per_minute=1000,
    )
    return StorageService(settings)


@pytest.fixture()
def scripted_workflow() -> ScriptedWorkflow:
    return ScriptedWorkflow()


@pytest.fixture()
def api_engine():
    get_settings.cache_clear()
    reset_db_state()
    limiter.reset()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    reset_db_state()
    get_settings.cache_clear()
    limiter.reset()


@pytest.fixture()
def client(api_engine, tmp_path, scripted_workflow):
    """HTTP client with mocked AI workflow and temp storage."""
    get_settings.cache_clear()
    settings = Settings(
        database_url="sqlite://",
        jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
        load_ai_models=False,
        warm_load_models=False,
        storage_root=str(tmp_path / "storage"),
        max_upload_bytes=50_000,
        inference_concurrency=1,
        rate_limit_login_per_minute=1000,
        rate_limit_signup_per_minute=1000,
        rate_limit_generate_per_minute=1000,
    )
    storage = StorageService(settings)
    SessionLocal = sessionmaker(
        bind=api_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    def _override_get_db():
        session = SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    application = create_app(
        settings=settings,
        workflow=scripted_workflow,  # type: ignore[arg-type]
        storage=storage,
    )
    application.dependency_overrides[get_db] = _override_get_db
    with TestClient(application) as test_client:
        test_client.app.state.scripted_workflow = scripted_workflow
        yield test_client
    application.dependency_overrides.clear()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def signup_and_login(
    client: TestClient,
    *,
    username: str,
    password: str = "password123",
    display_name: str | None = None,
) -> tuple[dict, str]:
    payload = {"username": username, "password": password}
    if display_name is not None:
        payload["display_name"] = display_name
    signup = client.post("/api/auth/signup", json=payload)
    assert signup.status_code == 201, signup.text
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return signup.json(), token


def create_conversation(client: TestClient, token: str, title: str = "New Chat") -> dict:
    response = client.post(
        "/api/conversations",
        json={"title": title},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()
