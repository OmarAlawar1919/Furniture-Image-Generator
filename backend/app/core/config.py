"""Application settings (Pydantic Settings v2).

Preserves Phase 1 AI configuration and adds Phase 2 database/auth settings.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration loaded from environment / `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Application / database / auth (Phase 2) ---
    app_name: str = "Furniture AI API"
    debug: bool = False
    allow_insecure_jwt_default: bool = Field(
        default=False,
        alias="ALLOW_INSECURE_JWT_DEFAULT",
    )
    database_url: str = Field(
        default="sqlite:///./app.db",
        alias="DATABASE_URL",
    )
    jwt_secret_key: str = Field(
        default="dev-only-change-me-use-openssl-rand-hex-32!!",
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    access_token_expire_minutes: int = Field(
        default=60,
        alias="ACCESS_TOKEN_EXPIRE_MINUTES",
    )
    username_min_length: int = 3
    username_max_length: int = 32
    password_min_length: int = 8
    log_level: str = "INFO"
    # Comma-separated origins; empty = CORS middleware not enabled (Streamlit server-side)
    cors_origins: str = Field(default="", alias="CORS_ORIGINS")
    rate_limit_login_per_minute: int = Field(default=10, alias="RATE_LIMIT_LOGIN_PER_MINUTE")
    rate_limit_signup_per_minute: int = Field(default=5, alias="RATE_LIMIT_SIGNUP_PER_MINUTE")
    rate_limit_generate_per_minute: int = Field(
        default=20,
        alias="RATE_LIMIT_GENERATE_PER_MINUTE",
    )

    # --- Storage / inference (Phase 3) ---
    storage_root: str = Field(default="./storage", alias="STORAGE_ROOT")
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, alias="MAX_UPLOAD_BYTES")
    load_ai_models: bool = Field(default=True, alias="LOAD_AI_MODELS")
    warm_load_models: bool = Field(
        default=True,
        alias="WARM_LOAD_MODELS",
        description="Eagerly load SD/classifier/Qwen at startup when LOAD_AI_MODELS is true",
    )
    inference_concurrency: int = Field(default=1, alias="INFERENCE_CONCURRENCY")
    prompt_min_length: int = 1
    prompt_max_length: int = 4000

    # --- Stable Diffusion v1.5 (Phase 1) ---
    sd_model_id: str = Field(
        default="runwayml/stable-diffusion-v1-5",
        alias="SD_MODEL_ID",
    )
    sd_local_files_only: bool = Field(default=False, alias="SD_LOCAL_FILES_ONLY")
    sd_num_inference_steps: int = Field(default=30, alias="SD_NUM_INFERENCE_STEPS")
    sd_guidance_scale: float = Field(default=7.5, alias="SD_GUIDANCE_SCALE")
    sd_system_style: str = (
        "photorealistic, 4K, sharp focus, professional studio lighting, highly detailed"
    )
    sd_negative_prompt: str = (
        "blurry, low quality, distorted proportions, extra limbs, watermark, "
        "cartoon, illustration"
    )

    # --- Zero-shot classifier (Phase 1) ---
    classifier_model_id: str = Field(
        default="MoritzLaurer/ModernBERT-base-zeroshot-v2.0",
        alias="CLASSIFIER_MODEL_ID",
    )
    classify_threshold: float = Field(default=0.35, alias="CLASSIFY_THRESHOLD")
    furniture_guard_threshold: float = Field(
        default=0.5,
        alias="FURNITURE_GUARD_THRESHOLD",
    )

    # --- Qwen2.5 text GGUF (Phase 1) ---
    qwen_model_repo: str = Field(
        default="Qwen/Qwen2.5-3B-Instruct-GGUF",
        alias="QWEN_MODEL_REPO",
    )
    qwen_gguf_file: str = Field(
        default="qwen2.5-3b-instruct-q4_k_m.gguf",
        alias="QWEN_GGUF_FILE",
    )

    # --- Qwen Image Edit (Phase 1) ---
    edit_gguf_repo: str = Field(
        default="QuantStack/Qwen-Image-Edit-2509-GGUF",
        alias="EDIT_GGUF_REPO",
    )
    edit_gguf_file: str = Field(
        default="Qwen-Image-Edit-2509-Q5_K_M.gguf",
        alias="EDIT_GGUF_FILE",
    )
    edit_gguf_local_path: Optional[str] = Field(default=None, alias="EDIT_GGUF_LOCAL_PATH")
    edit_base_pipeline_id: str = Field(
        default="Qwen/Qwen-Image-Edit-2509",
        alias="EDIT_BASE_PIPELINE_ID",
    )
    edit_num_inference_steps: int = Field(default=40, alias="EDIT_NUM_INFERENCE_STEPS")
    edit_true_cfg_scale: float = Field(default=4.0, alias="EDIT_TRUE_CFG_SCALE")
    edit_guidance_scale: float = Field(default=1.0, alias="EDIT_GUIDANCE_SCALE")
    edit_enable_cpu_offload: bool = Field(default=True, alias="EDIT_ENABLE_CPU_OFFLOAD")

    # --- Device (Phase 1) ---
    device_override: Optional[str] = Field(default=None, alias="DEVICE_OVERRIDE")
    force_cpu: bool = Field(default=False, alias="FORCE_CPU")

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_length(cls, value: str) -> str:
        if not value or len(value) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return value

    @model_validator(mode="after")
    def reject_placeholder_jwt_secret(self) -> "Settings":
        insecure_markers = (
            "replace-with",
            "change-me",
            "dev-only-change-me",
            "example",
            "your-secret",
        )
        lowered = self.jwt_secret_key.lower()
        if not self.allow_insecure_jwt_default and any(
            m in lowered for m in insecure_markers
        ):
            raise ValueError(
                "JWT_SECRET_KEY looks like a placeholder. Set a strong random secret "
                "(e.g. openssl rand -hex 32) or set ALLOW_INSECURE_JWT_DEFAULT=true for local only."
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        if not self.cors_origins.strip():
            return []
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sqlalchemy_database_url(self) -> str:
        """Return a SQLAlchemy-compatible URL (sqlite needs check_same_thread off via connect_args)."""
        return self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once (cached). Clear cache in tests via ``get_settings.cache_clear()``."""
    return Settings()
