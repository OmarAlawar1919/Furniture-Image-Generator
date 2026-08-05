"""Authentication routes: signup, login, me."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from app.api.dependencies import CurrentUser, DbSession
from app.core.rate_limit import limiter
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse, UserPublic
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_key(request: Request, prefix: str) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    else:
        ip = request.client.host if request.client else "unknown"
    return f"{prefix}:{ip}"


@router.post(
    "/signup",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED,
)
def signup(payload: SignupRequest, request: Request, db: DbSession) -> UserPublic:
    settings = request.app.state.settings
    key = _client_key(request, "signup")
    if not limiter.allow(
        key,
        limit=settings.rate_limit_signup_per_minute,
        window_seconds=60,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-up attempts. Please try again later.",
        )
    try:
        user = auth_service.signup(db, payload)
    except auth_service.UsernameTakenError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return auth_service.user_to_public(user)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: DbSession) -> TokenResponse:
    settings = request.app.state.settings
    key = _client_key(request, "login")
    if not limiter.allow(
        key,
        limit=settings.rate_limit_login_per_minute,
        window_seconds=60,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )
    try:
        return auth_service.login(db, payload)
    except auth_service.InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        ) from None


@router.get("/me", response_model=UserPublic)
def me(current_user: CurrentUser) -> UserPublic:
    return auth_service.user_to_public(current_user)
