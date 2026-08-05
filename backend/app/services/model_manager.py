"""Centralized model loading and access.

Loads each heavy model at most once. Holds no user/conversation state.
"""

from __future__ import annotations

from threading import Lock
from typing import Any, Optional

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class ModelLoadError(RuntimeError):
    """Raised when a required model fails to load."""


class ModelManager:
    """Detect device/dtype and lazy-load shared model instances.

    Dependency injection: pass a custom ``settings`` instance or subclass
    for tests. Do not put per-user images or prompts on this object.
    """

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._lock = Lock()

        self._torch: Any = None
        self._device: Optional[str] = None
        self._dtype: Any = None

        self._sd_pipe: Any = None
        self._classifier: Any = None
        self._qwen_tokenizer: Any = None
        self._qwen_model: Any = None
        self._edit_pipe: Any = None
        self._edit_load_error: Optional[BaseException] = None

    # ------------------------------------------------------------------
    # Device / dtype
    # ------------------------------------------------------------------

    def _ensure_torch(self) -> Any:
        if self._torch is None:
            import torch

            self._torch = torch
        return self._torch

    @property
    def device(self) -> str:
        if self._device is not None:
            return self._device
        if self.settings.force_cpu:
            self._device = "cpu"
            return self._device
        if self.settings.device_override:
            self._device = self.settings.device_override
            return self._device
        torch = self._ensure_torch()
        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        return self._device

    @property
    def dtype(self) -> Any:
        if self._dtype is not None:
            return self._dtype
        torch = self._ensure_torch()
        self._dtype = torch.float16 if self.device == "cuda" else torch.float32
        return self._dtype

    @property
    def edit_dtype(self) -> Any:
        torch = self._ensure_torch()
        return torch.bfloat16 if self.device == "cuda" else torch.float32

    # ------------------------------------------------------------------
    # Stable Diffusion
    # ------------------------------------------------------------------

    def get_sd_pipeline(self) -> Any:
        with self._lock:
            if self._sd_pipe is not None:
                return self._sd_pipe
            try:
                from diffusers import StableDiffusionPipeline

                logger.info(
                    "Loading Stable Diffusion from %s (local_files_only=%s)",
                    self.settings.sd_model_id,
                    self.settings.sd_local_files_only,
                )
                pipe = StableDiffusionPipeline.from_pretrained(
                    self.settings.sd_model_id,
                    torch_dtype=self.dtype,
                    local_files_only=self.settings.sd_local_files_only,
                )
                pipe = pipe.to(self.device)
                self._sd_pipe = pipe
                logger.info("Stable Diffusion pipeline ready on %s", self.device)
                return self._sd_pipe
            except Exception as exc:  # noqa: BLE001
                raise ModelLoadError(
                    f"Failed to load Stable Diffusion '{self.settings.sd_model_id}': {exc}"
                ) from exc

    # ------------------------------------------------------------------
    # Zero-shot classifier
    # ------------------------------------------------------------------

    def get_classifier(self) -> Any:
        with self._lock:
            if self._classifier is not None:
                return self._classifier
            try:
                from transformers import pipeline as hf_pipeline

                device_index = 0 if self.device == "cuda" else -1
                logger.info(
                    "Loading zero-shot classifier %s (device=%s)",
                    self.settings.classifier_model_id,
                    device_index,
                )
                self._classifier = hf_pipeline(
                    "zero-shot-classification",
                    model=self.settings.classifier_model_id,
                    device=device_index,
                )
                logger.info("Classifier ready")
                return self._classifier
            except Exception as exc:  # noqa: BLE001
                raise ModelLoadError(
                    f"Failed to load classifier '{self.settings.classifier_model_id}': {exc}"
                ) from exc

    # ------------------------------------------------------------------
    # Qwen2.5 text GGUF
    # ------------------------------------------------------------------

    def get_qwen_text(self) -> tuple[Any, Any]:
        """Return ``(tokenizer, model)`` for Qwen2.5 Instruct GGUF."""
        with self._lock:
            if self._qwen_tokenizer is not None and self._qwen_model is not None:
                return self._qwen_tokenizer, self._qwen_model
            try:
                from transformers import AutoModelForCausalLM, AutoTokenizer

                repo = self.settings.qwen_model_repo
                gguf = self.settings.qwen_gguf_file
                logger.info("Loading Qwen2.5 text GGUF %s / %s", repo, gguf)
                tokenizer = AutoTokenizer.from_pretrained(repo, gguf_file=gguf)
                model = AutoModelForCausalLM.from_pretrained(
                    repo,
                    gguf_file=gguf,
                    torch_dtype=self.dtype,
                ).to(self.device)
                self._qwen_tokenizer = tokenizer
                self._qwen_model = model
                logger.info("Qwen2.5 text model ready on %s", self.device)
                return self._qwen_tokenizer, self._qwen_model
            except Exception as exc:  # noqa: BLE001
                raise ModelLoadError(
                    f"Failed to load Qwen2.5 GGUF '{self.settings.qwen_model_repo}/"
                    f"{self.settings.qwen_gguf_file}': {exc}"
                ) from exc

    # ------------------------------------------------------------------
    # Qwen Image Edit GGUF
    # ------------------------------------------------------------------

    def get_edit_pipeline(self) -> Any:
        """Load Qwen-Image-Edit with QuantStack GGUF transformer.

        Corrected loading notes (vs fragile notebook try/except):
        - Resolve GGUF via ``EDIT_GGUF_LOCAL_PATH`` or ``hf_hub_download``.
        - Prefer ``QwenImageEditPlusPipeline``, fall back to ``QwenImageEditPipeline``.
        - Optionally enable CPU offload on CUDA to reduce VRAM pressure.
        - Requires a recent ``diffusers`` build with GGUF + Qwen Image Edit support.
        """
        with self._lock:
            if self._edit_pipe is not None:
                return self._edit_pipe
            if self._edit_load_error is not None and self._edit_pipe is None:
                # Allow retry only if previously failed? Keep fail-fast with clear error.
                raise ModelLoadError(
                    f"Qwen-Image-Edit previously failed to load: {self._edit_load_error}"
                ) from self._edit_load_error

            try:
                from huggingface_hub import hf_hub_download
                from diffusers import GGUFQuantizationConfig, QwenImageTransformer2DModel

                try:
                    from diffusers import QwenImageEditPlusPipeline as EditPipeline
                except ImportError:
                    from diffusers import QwenImageEditPipeline as EditPipeline  # type: ignore

                gguf_path = self.settings.edit_gguf_local_path
                if not gguf_path:
                    logger.info(
                        "Downloading edit GGUF %s / %s",
                        self.settings.edit_gguf_repo,
                        self.settings.edit_gguf_file,
                    )
                    gguf_path = hf_hub_download(
                        repo_id=self.settings.edit_gguf_repo,
                        filename=self.settings.edit_gguf_file,
                    )
                logger.info("Edit GGUF path: %s", gguf_path)

                transformer = QwenImageTransformer2DModel.from_single_file(
                    gguf_path,
                    quantization_config=GGUFQuantizationConfig(
                        compute_dtype=self.edit_dtype
                    ),
                    torch_dtype=self.edit_dtype,
                )
                pipe = EditPipeline.from_pretrained(
                    self.settings.edit_base_pipeline_id,
                    transformer=transformer,
                    torch_dtype=self.edit_dtype,
                )
                if (
                    self.settings.edit_enable_cpu_offload
                    and self.device == "cuda"
                    and hasattr(pipe, "enable_model_cpu_offload")
                ):
                    pipe.enable_model_cpu_offload()
                else:
                    pipe.to(self.device)

                self._edit_pipe = pipe
                logger.info("Qwen-Image-Edit pipeline ready")
                return self._edit_pipe
            except Exception as exc:  # noqa: BLE001
                self._edit_load_error = exc
                raise ModelLoadError(
                    "Failed to load Qwen-Image-Edit GGUF. "
                    "Install a recent diffusers build with GGUF + Qwen Image Edit support "
                    "(e.g. pip install -U 'git+https://github.com/huggingface/diffusers'). "
                    f"Underlying error: {exc}"
                ) from exc

    def unload_all(self) -> None:
        """Drop references to loaded models (caller may free CUDA cache)."""
        with self._lock:
            self._sd_pipe = None
            self._classifier = None
            self._qwen_tokenizer = None
            self._qwen_model = None
            self._edit_pipe = None
            self._edit_load_error = None
            logger.info("All model references cleared")
