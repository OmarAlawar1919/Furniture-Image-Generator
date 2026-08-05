"""HTTP client for the Furniture AI FastAPI backend.

Communicates over HTTP only — never imports backend model pipelines.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

import httpx

from config import FrontendSettings, get_settings

PENDING_STATUSES = frozenset(
    {
        "awaiting_user_decision",
        "awaiting_rearrangement",
        "awaiting_edit",
        "need_image",
    }
)


class ApiError(Exception):
    """Safe, user-facing API failure (no stack traces)."""

    def __init__(self, message: str, *, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ApiClient:
    """Reusable FastAPI client with Bearer auth and safe error mapping."""

    def __init__(
        self,
        settings: Optional[FrontendSettings] = None,
        *,
        on_unauthorized: Optional[Callable[[], None]] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.on_unauthorized = on_unauthorized
        self._token: Optional[str] = None
        self._client = httpx.Client(
            base_url=self.settings.backend_url,
            timeout=httpx.Timeout(
                self.settings.request_timeout_seconds,
                connect=self.settings.connect_timeout_seconds,
            ),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def set_token(self, token: Optional[str]) -> None:
        self._token = token

    def get_token(self) -> Optional[str]:
        return self._token

    def _auth_headers(self) -> dict[str, str]:
        if not self._token:
            return {}
        return {"Authorization": f"Bearer {self._token}"}

    def _safe_detail(self, response: httpx.Response, fallback: str) -> str:
        try:
            data = response.json()
        except Exception:  # noqa: BLE001
            return fallback
        detail = data.get("detail", fallback)
        if isinstance(detail, list):
            # FastAPI validation errors
            parts = []
            for item in detail:
                if isinstance(item, dict) and "msg" in item:
                    parts.append(str(item["msg"]))
                else:
                    parts.append(str(item))
            return "; ".join(parts) if parts else fallback
        if isinstance(detail, dict):
            return str(detail.get("msg") or detail)
        return str(detail) if detail else fallback

    def _raise_for_status(self, response: httpx.Response, fallback: str) -> None:
        if response.status_code == 401:
            if self.on_unauthorized is not None:
                self.on_unauthorized()
            raise ApiError(
                "Your session has expired. Please sign in again.",
                status_code=401,
            )
        if response.status_code >= 400:
            raise ApiError(
                self._safe_detail(response, fallback),
                status_code=response.status_code,
            )

    def _request(
        self,
        method: str,
        path: str,
        *,
        auth: bool = False,
        fallback: str = "Request failed",
        **kwargs: Any,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if auth:
            headers.update(self._auth_headers())
        try:
            response = self._client.request(method, path, headers=headers, **kwargs)
        except httpx.ConnectError as exc:
            raise ApiError(
                "Cannot reach the backend. Check that FastAPI is running and BACKEND_URL is correct."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ApiError(
                "The request timed out. The AI model may still be busy — try again shortly."
            ) from exc
        except httpx.HTTPError as exc:
            raise ApiError("A network error occurred. Please try again.") from exc
        self._raise_for_status(response, fallback)
        return response

    # --- Auth ---

    def signup(
        self,
        *,
        username: str,
        password: str,
        display_name: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"username": username, "password": password}
        if display_name:
            payload["display_name"] = display_name
        response = self._request(
            "POST",
            "/api/auth/signup",
            json=payload,
            fallback="Sign-up failed",
        )
        return response.json()

    def login(self, *, username: str, password: str) -> str:
        response = self._request(
            "POST",
            "/api/auth/login",
            json={"username": username, "password": password},
            fallback="Invalid username or password",
        )
        data = response.json()
        token = data.get("access_token")
        if not token:
            raise ApiError("Login succeeded but no access token was returned.")
        self.set_token(token)
        return token

    def me(self) -> dict[str, Any]:
        response = self._request(
            "GET",
            "/api/auth/me",
            auth=True,
            fallback="Could not load your profile",
        )
        return response.json()

    # --- Conversations ---

    def list_conversations(self) -> list[dict[str, Any]]:
        response = self._request(
            "GET",
            "/api/conversations",
            auth=True,
            fallback="Could not load conversations",
        )
        return response.json()

    def create_conversation(self, title: str = "New Chat") -> dict[str, Any]:
        response = self._request(
            "POST",
            "/api/conversations",
            auth=True,
            json={"title": title},
            fallback="Could not create conversation",
        )
        return response.json()

    def rename_conversation(self, conversation_id: str, title: str) -> dict[str, Any]:
        response = self._request(
            "PATCH",
            f"/api/conversations/{conversation_id}",
            auth=True,
            json={"title": title},
            fallback="Could not rename conversation",
        )
        return response.json()

    def delete_conversation(self, conversation_id: str) -> None:
        self._request(
            "DELETE",
            f"/api/conversations/{conversation_id}",
            auth=True,
            fallback="Could not delete conversation",
        )

    def list_messages(self, conversation_id: str) -> dict[str, Any]:
        response = self._request(
            "GET",
            f"/api/conversations/{conversation_id}/messages",
            auth=True,
            fallback="Could not load messages",
        )
        return response.json()

    # --- Generation ---

    def generate(
        self,
        conversation_id: str,
        *,
        prompt: str,
        image_bytes: Optional[bytes] = None,
        image_filename: Optional[str] = None,
        image_mime: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._multipart_generate(
            f"/api/conversations/{conversation_id}/generate",
            prompt=prompt,
            image_bytes=image_bytes,
            image_filename=image_filename,
            image_mime=image_mime,
        )

    def follow_up(
        self,
        conversation_id: str,
        *,
        prompt: str,
        image_bytes: Optional[bytes] = None,
        image_filename: Optional[str] = None,
        image_mime: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._multipart_generate(
            f"/api/conversations/{conversation_id}/follow-up",
            prompt=prompt,
            image_bytes=image_bytes,
            image_filename=image_filename,
            image_mime=image_mime,
        )

    def _multipart_generate(
        self,
        path: str,
        *,
        prompt: str,
        image_bytes: Optional[bytes],
        image_filename: Optional[str],
        image_mime: Optional[str],
    ) -> dict[str, Any]:
        files = None
        data = {"prompt": prompt}
        if image_bytes is not None:
            name = image_filename or "upload.png"
            mime = image_mime or "application/octet-stream"
            files = {"image": (name, image_bytes, mime)}
        response = self._request(
            "POST",
            path,
            auth=True,
            data=data,
            files=files,
            fallback="Generation failed",
        )
        return response.json()

    def fetch_asset_bytes(self, image_url_or_path: str) -> bytes:
        """Fetch protected image bytes with the Bearer token."""
        path = image_url_or_path
        if path.startswith("http://") or path.startswith("https://"):
            # Absolute URL — use full request
            headers = self._auth_headers()
            try:
                response = self._client.get(path, headers=headers)
            except httpx.HTTPError as exc:
                raise ApiError("Could not download the image.") from exc
            self._raise_for_status(response, "Could not download the image.")
            return response.content

        if not path.startswith("/"):
            path = f"/{path}"
        response = self._request(
            "GET",
            path,
            auth=True,
            fallback="Could not download the image.",
        )
        return response.content

    def health(self) -> dict[str, Any]:
        response = self._request("GET", "/health", fallback="Backend health check failed")
        return response.json()
