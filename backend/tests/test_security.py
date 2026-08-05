"""Phase 5 security and isolation tests (mocked AI)."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.core.security import create_access_token, hash_password
from app.db.session import get_db, reset_db_state
from app.main import create_app
from app.repositories import user_repository
from app.services.furniture_workflow import FurnitureWorkflow
from app.services.storage_service import (
    InvalidImageError,
    OversizedImageError,
    PathTraversalError,
    StorageService,
)
from tests.conftest import (
    ScriptedWorkflow,
    auth_header,
    create_conversation,
    signup_and_login,
)


def _png_bytes(color=(9, 9, 9), size=(24, 24)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_inactive_user_rejected(client: TestClient, api_engine):
    _, token = signup_and_login(client, username="inactive_u")
    with Session(bind=api_engine) as db:
        user = user_repository.get_user_by_username(db, "inactive_u")
        assert user is not None
        user.is_active = False
        db.commit()
    response = client.get("/api/auth/me", headers=auth_header(token))
    assert response.status_code == 401


def test_password_hash_never_in_responses(client: TestClient):
    response = client.post(
        "/api/auth/signup",
        json={"username": "hashcheck", "password": "password123"},
    )
    body = response.json()
    assert "password" not in body
    assert "password_hash" not in body
    assert "password_hash" not in response.text


def test_user_a_cannot_post_message_to_user_b_conversation(client: TestClient):
    _, token_a = signup_and_login(client, username="msg_a")
    _, token_b = signup_and_login(client, username="msg_b")
    conv_b = create_conversation(client, token_b)
    response = client.post(
        f"/api/conversations/{conv_b['public_id']}/messages",
        json={"content": "hijack"},
        headers=auth_header(token_a),
    )
    assert response.status_code == 404


def test_message_role_forced_to_user(client: TestClient):
    _, token = signup_and_login(client, username="role_force")
    conv = create_conversation(client, token)
    # Even if a client tries to send role, schema no longer accepts it
    response = client.post(
        f"/api/conversations/{conv['public_id']}/messages",
        json={"content": "hello", "role": "assistant"},
        headers=auth_header(token),
    )
    # Extra field ignored by Pydantic default OR 422 — either way role must be user
    if response.status_code == 201:
        assert response.json()["role"] == "user"
    else:
        assert response.status_code == 422


def test_pending_state_is_conversation_specific(client: TestClient):
    _, token = signup_and_login(client, username="pend_scope")
    c1 = create_conversation(client, token, title="C1")
    c2 = create_conversation(client, token, title="C2")
    client.post(
        f"/api/conversations/{c1['public_id']}/generate",
        data={"prompt": "create an image of a chair"},
        headers=auth_header(token),
    )
    # Follow-up on C2 with no pending should fail validation
    response = client.post(
        f"/api/conversations/{c2['public_id']}/follow-up",
        data={"prompt": "no"},
        headers=auth_header(token),
    )
    assert response.status_code == 400


def test_path_traversal_blocked(tmp_path: Path):
    storage = StorageService(
        Settings(
            jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
            storage_root=str(tmp_path / "stor"),
            load_ai_models=False,
        )
    )
    with pytest.raises(PathTraversalError):
        storage.resolve_safe("../etc/passwd")
    with pytest.raises(PathTraversalError):
        storage.resolve_safe(str(tmp_path / "outside.txt"))


def test_mime_spoofing_rejected(tmp_path: Path):
    storage = StorageService(
        Settings(
            jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
            storage_root=str(tmp_path / "stor"),
            load_ai_models=False,
            max_upload_bytes=100_000,
        )
    )
    png = _png_bytes()
    with pytest.raises(InvalidImageError):
        storage.validate_and_load_upload(
            data=png,
            filename="pic.png",
            content_type="image/webp",  # claims webp but content is PNG
        )


def test_unsupported_extension_rejected(tmp_path: Path):
    storage = StorageService(
        Settings(
            jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
            storage_root=str(tmp_path / "stor"),
            load_ai_models=False,
        )
    )
    with pytest.raises(InvalidImageError):
        storage.validate_and_load_upload(
            data=_png_bytes(),
            filename="malware.exe",
            content_type="image/png",
        )


def test_asset_path_cannot_escape_storage(client: TestClient, api_engine, tmp_path):
    """Even if DB were poisoned with a path escape, resolve_safe must block."""
    _, token = signup_and_login(client, username="esc_user")
    conv = create_conversation(client, token)
    gen = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A detailed oak chair"},
        headers=auth_header(token),
    ).json()
    asset_id = gen["image_id"]
    from uuid import UUID

    from app.db.models.generated_asset import GeneratedAsset
    from app.repositories import conversation_repository as conv_repo

    with Session(bind=api_engine) as db:
        user = user_repository.get_user_by_username(db, "esc_user")
        asset = conv_repo.get_user_asset(
            db, asset_public_id=UUID(asset_id), user_id=user.id
        )
        assert asset is not None
        asset.file_path = "../../etc/passwd"
        db.commit()

    response = client.get(f"/api/assets/{asset_id}", headers=auth_header(token))
    assert response.status_code == 404


def test_deleted_conversation_removes_disk_files(client: TestClient, tmp_path):
    _, token = signup_and_login(client, username="del_files")
    conv = create_conversation(client, token)
    gen = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A detailed blue sofa"},
        headers=auth_header(token),
    ).json()
    storage: StorageService = client.app.state.storage
    # Find any file under storage root
    root = Path(storage.root)
    files_before = list(root.rglob("*.png"))
    assert files_before, "expected generated png on disk"

    response = client.delete(
        f"/api/conversations/{conv['public_id']}",
        headers=auth_header(token),
    )
    assert response.status_code == 204
    files_after = [p for p in root.rglob("*.png") if p.is_file()]
    assert files_after == []


def test_login_rate_limit(api_engine, tmp_path):
    get_settings.cache_clear()
    reset_db_state()
    limiter.reset()
    settings = Settings(
        database_url="sqlite://",
        jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
        load_ai_models=False,
        storage_root=str(tmp_path / "rl"),
        rate_limit_login_per_minute=3,
        rate_limit_signup_per_minute=100,
        rate_limit_generate_per_minute=100,
    )
    workflow = ScriptedWorkflow()
    storage = StorageService(settings)
    SessionLocal = sessionmaker(
        bind=api_engine, autoflush=False, autocommit=False, expire_on_commit=False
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

    application = create_app(settings=settings, workflow=workflow, storage=storage)  # type: ignore[arg-type]
    application.dependency_overrides[get_db] = _override_get_db
    with TestClient(application) as client:
        client.post(
            "/api/auth/signup",
            json={"username": "rluser", "password": "password123"},
        )
        codes = []
        for _ in range(5):
            codes.append(
                client.post(
                    "/api/auth/login",
                    json={"username": "rluser", "password": "wrongpassword"},
                ).status_code
            )
        assert 429 in codes
    application.dependency_overrides.clear()
    limiter.reset()


def test_error_response_has_no_traceback(client: TestClient):
    response = client.post(
        "/api/auth/login",
        json={"username": "nobody", "password": "password123"},
    )
    assert response.status_code == 401
    assert "Traceback" not in response.text
    assert "File \"" not in response.text


def test_jwt_placeholder_rejected():
    get_settings.cache_clear()
    with pytest.raises(Exception):
        Settings(
            jwt_secret_key="replace-with-a-long-random-secret-please",
            allow_insecure_jwt_default=False,
        )


def test_no_global_last_generated_image_attr():
    assert not hasattr(FurnitureWorkflow, "last_generated_image")


def test_concurrent_users_isolated(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_conc_a")
    _, token_b = signup_and_login(client, username="iso_conc_b")
    ca = create_conversation(client, token_a)
    cb = create_conversation(client, token_b)
    ga = client.post(
        f"/api/conversations/{ca['public_id']}/generate",
        data={"prompt": "A detailed red sofa for A"},
        headers=auth_header(token_a),
    ).json()
    gb = client.post(
        f"/api/conversations/{cb['public_id']}/generate",
        data={"prompt": "A detailed blue sofa for B"},
        headers=auth_header(token_b),
    ).json()
    assert ga["image_id"] != gb["image_id"]
    assert (
        client.get(f"/api/assets/{ga['image_id']}", headers=auth_header(token_b)).status_code
        == 404
    )
    assert (
        client.get(f"/api/assets/{gb['image_id']}", headers=auth_header(token_a)).status_code
        == 404
    )


def test_expired_token_safe_401(client: TestClient):
    _, token = signup_and_login(client, username="exp_safe")
    settings = get_settings()
    payload = jwt.decode(
        token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
    )
    expired = jwt.encode(
        {
            "sub": payload["sub"],
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get("/api/auth/me", headers=auth_header(expired))
    assert response.status_code == 401
    assert response.json()["detail"]
