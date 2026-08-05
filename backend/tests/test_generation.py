"""Phase 3 generation, assets, isolation, and inference concurrency tests."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from PIL import Image

from app.services.furniture_workflow import FurnitureWorkflow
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


def test_successful_generation(client: TestClient):
    _, token = signup_and_login(client, username="gen_ok")
    conv = create_conversation(client, token)
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A modern blue sofa with oak legs, detailed"},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "generated"
    assert body["classification"] == "furniture"
    assert body["image_id"] is not None
    assert body["image_url"].startswith("/api/assets/")
    assert body["conversation_id"] == conv["public_id"]


def test_pending_follow_up_response(client: TestClient):
    _, token = signup_and_login(client, username="pending_user")
    conv = create_conversation(client, token)
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "create an image of a chair"},
        headers=auth_header(token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "awaiting_user_decision"
    assert body["image_id"] is None


def test_follow_up_completion(client: TestClient):
    _, token = signup_and_login(client, username="follow_user")
    conv = create_conversation(client, token)
    first = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "create an image of a chair"},
        headers=auth_header(token),
    )
    assert first.json()["status"] == "awaiting_user_decision"
    second = client.post(
        f"/api/conversations/{conv['public_id']}/follow-up",
        data={"prompt": "no"},
        headers=auth_header(token),
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["status"] == "generated"
    assert body["image_id"] is not None


def test_unsupported_prompt(client: TestClient):
    _, token = signup_and_login(client, username="unsup_user")
    conv = create_conversation(client, token)
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "write a poem about the weather"},
        headers=auth_header(token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unsupported"
    assert "furniture" in body["assistant_message"].lower()


def test_missing_image_response(client: TestClient):
    _, token = signup_and_login(client, username="needimg")
    conv = create_conversation(client, token)
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "change the chair color to red"},
        headers=auth_header(token),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "need_image"


def test_invalid_upload_rejection(client: TestClient):
    _, token = signup_and_login(client, username="badupload")
    conv = create_conversation(client, token)
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A detailed oak chair"},
        files={"image": ("notes.txt", b"not-an-image", "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 400


def test_oversized_upload_rejection(client: TestClient):
    _, token = signup_and_login(client, username="bigupload")
    conv = create_conversation(client, token)
    huge = b"x" * 60_000  # max_upload_bytes in fixture is 50_000
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A detailed oak chair"},
        files={"image": ("big.png", huge, "image/png")},
        headers=auth_header(token),
    )
    assert response.status_code == 413


def test_generated_asset_is_saved(client: TestClient):
    _, token = signup_and_login(client, username="asset_save")
    conv = create_conversation(client, token)
    gen = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A modern blue sofa with oak legs"},
        headers=auth_header(token),
    ).json()
    asset_id = gen["image_id"]
    assert asset_id
    asset = client.get(f"/api/assets/{asset_id}", headers=auth_header(token))
    assert asset.status_code == 200
    assert asset.headers["content-type"].startswith("image/")


def test_asset_endpoint_returns_owner_image(client: TestClient):
    _, token = signup_and_login(client, username="owner_asset")
    conv = create_conversation(client, token)
    gen = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A red leather armchair detailed"},
        headers=auth_header(token),
    ).json()
    response = client.get(
        gen["image_url"],
        headers=auth_header(token),
    )
    assert response.status_code == 200
    Image.open(io.BytesIO(response.content)).verify()


def test_user_a_cannot_access_user_b_image(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_img_a")
    _, token_b = signup_and_login(client, username="iso_img_b")
    conv_b = create_conversation(client, token_b)
    gen_b = client.post(
        f"/api/conversations/{conv_b['public_id']}/generate",
        data={"prompt": "A detailed walnut desk"},
        headers=auth_header(token_b),
    ).json()
    response = client.get(
        f"/api/assets/{gen_b['image_id']}",
        headers=auth_header(token_a),
    )
    assert response.status_code == 404


def test_user_a_cannot_generate_in_user_b_conversation(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_gen_a")
    _, token_b = signup_and_login(client, username="iso_gen_b")
    conv_b = create_conversation(client, token_b)
    response = client.post(
        f"/api/conversations/{conv_b['public_id']}/generate",
        data={"prompt": "A detailed blue sofa"},
        headers=auth_header(token_a),
    )
    assert response.status_code == 404


def test_user_a_cannot_continue_user_b_pending(client: TestClient):
    _, token_a = signup_and_login(client, username="iso_pend_a")
    _, token_b = signup_and_login(client, username="iso_pend_b")
    conv_b = create_conversation(client, token_b)
    client.post(
        f"/api/conversations/{conv_b['public_id']}/generate",
        data={"prompt": "create an image of a chair"},
        headers=auth_header(token_b),
    )
    response = client.post(
        f"/api/conversations/{conv_b['public_id']}/follow-up",
        data={"prompt": "no"},
        headers=auth_header(token_a),
    )
    assert response.status_code == 404


def test_latest_conversation_image_selected(client: TestClient):
    _, token = signup_and_login(client, username="latest_img")
    conv = create_conversation(client, token)
    first = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A detailed green sofa"},
        headers=auth_header(token),
    ).json()
    assert first["status"] == "generated"

    second = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "change the chair color to navy"},
        headers=auth_header(token),
    )
    assert second.status_code == 200
    body = second.json()
    assert body["status"] == "edited"
    wf: ScriptedWorkflow = client.app.state.scripted_workflow
    assert wf.last_kwargs["latest_conversation_image"] is not None
    assert wf.last_kwargs["uploaded_image"] is None


def test_images_never_shared_between_conversations(client: TestClient):
    _, token = signup_and_login(client, username="sep_conv")
    conv1 = create_conversation(client, token, title="C1")
    conv2 = create_conversation(client, token, title="C2")
    client.post(
        f"/api/conversations/{conv1['public_id']}/generate",
        data={"prompt": "A detailed oak table"},
        headers=auth_header(token),
    )
    response = client.post(
        f"/api/conversations/{conv2['public_id']}/generate",
        data={"prompt": "change the chair color to red"},
        headers=auth_header(token),
    )
    assert response.json()["status"] == "need_image"
    wf: ScriptedWorkflow = client.app.state.scripted_workflow
    assert wf.last_kwargs["latest_conversation_image"] is None


def test_no_global_last_generated_image():
    assert not hasattr(FurnitureWorkflow, "last_generated_image")


def test_model_service_not_loaded_per_request(client: TestClient):
    """Injected workflow path must not create ModelManager instances."""
    assert client.app.state.model_manager_init_count == 0
    assert client.app.state.model_manager is None
    _, token = signup_and_login(client, username="once_model")
    conv = create_conversation(client, token)
    for _ in range(3):
        client.post(
            f"/api/conversations/{conv['public_id']}/generate",
            data={"prompt": "A detailed modern chair"},
            headers=auth_header(token),
        )
    assert client.app.state.model_manager_init_count == 0
    wf: ScriptedWorkflow = client.app.state.scripted_workflow
    assert wf.calls == 3


def test_gpu_semaphore_protects_inference(api_engine, tmp_path):
    """Two overlapping inference calls must not run concurrently (max_active == 1)."""
    from app.core.config import Settings
    from app.db.session import get_db, reset_db_state
    from app.main import create_app
    from app.services.storage_service import StorageService
    from sqlalchemy.orm import sessionmaker

    get_settings = __import__("app.core.config", fromlist=["get_settings"]).get_settings
    get_settings.cache_clear()
    reset_db_state()

    settings = Settings(
        database_url="sqlite://",
        jwt_secret_key="test-secret-key-that-is-long-enough-for-hs256",
        load_ai_models=False,
        storage_root=str(tmp_path / "sem_storage"),
        inference_concurrency=1,
        max_upload_bytes=50_000,
        rate_limit_login_per_minute=1000,
        rate_limit_signup_per_minute=1000,
        rate_limit_generate_per_minute=1000,
    )
    workflow = ScriptedWorkflow(delay_seconds=0.25)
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
        _, token = signup_and_login(client, username="sem_user")
        conv = create_conversation(client, token)
        url = f"/api/conversations/{conv['public_id']}/generate"
        headers = auth_header(token)

        def _call():
            return client.post(
                url,
                data={"prompt": "A detailed blue sofa number"},
                headers=headers,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_call)
            f2 = pool.submit(_call)
            r1 = f1.result()
            r2 = f2.result()
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert workflow.max_active == 1
        assert workflow.calls == 2

    application.dependency_overrides.clear()


def test_upload_image_used_for_edit(client: TestClient):
    _, token = signup_and_login(client, username="upload_edit")
    conv = create_conversation(client, token)
    response = client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "change the chair color to green"},
        files={"image": ("chair.png", _png_bytes(), "image/png")},
        headers=auth_header(token),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "edited"
    wf: ScriptedWorkflow = client.app.state.scripted_workflow
    assert wf.last_kwargs["uploaded_image"] is not None


def test_ready_endpoint_with_injected_workflow(client: TestClient):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["models_ready"] is True


def test_health_endpoint(client: TestClient):
    assert client.get("/health").json()["status"] == "ok"


def test_auto_title_on_first_message(client: TestClient):
    _, token = signup_and_login(client, username="title_user")
    conv = create_conversation(client, token, title="New Chat")
    client.post(
        f"/api/conversations/{conv['public_id']}/generate",
        data={"prompt": "A beautiful Scandinavian oak dining chair with linen"},
        headers=auth_header(token),
    )
    listed = client.get("/api/conversations", headers=auth_header(token)).json()
    assert listed[0]["title"] != "New Chat"
    assert "Scandinavian" in listed[0]["title"] or "oak" in listed[0]["title"].lower()
