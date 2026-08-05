"""Prompt classification and Qwen2.5 text helpers."""

from __future__ import annotations

import re
from typing import Optional, Protocol, Tuple

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.workflow import ClassificationLabel
from app.services.model_manager import ModelManager

logger = get_logger(__name__)

PROMPT_LABELS: Tuple[str, ...] = (
    ClassificationLabel.FURNITURE.value,
    ClassificationLabel.REARRANGEMENT.value,
    ClassificationLabel.EDITING.value,
    ClassificationLabel.NONE.value,
)

NON_FURNITURE_SUBJECTS: Tuple[str, ...] = (
    "cat",
    "dog",
    "animal",
    "person",
    "man",
    "woman",
    "child",
    "kid",
    "dragon",
    "car",
    "truck",
    "bike",
    "bicycle",
    "horse",
    "bird",
    "landscape",
    "mountain",
    "food",
    "fruit",
    "robot",
    "monster",
    "superhero",
    "character",
    "portrait",
    "face",
)

# Whole-phrase declines only (fixes notebook substring bug: "no" in "another")
DECLINE_PHRASES: Tuple[str, ...] = (
    "no",
    "nah",
    "skip",
    "not now",
    "don't want",
    "dont want",
    "no thanks",
    "no thank you",
)


class QwenChatPort(Protocol):
    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_new_tokens: int = 150,
        deterministic: bool = False,
    ) -> str: ...


class ClassificationService:
    """Zero-shot routing + furniture guards + Qwen YES/NO / ask messages."""

    def __init__(
        self,
        model_manager: Optional[ModelManager] = None,
        settings: Optional[Settings] = None,
        qwen_chat: Optional[QwenChatPort] = None,
        classifier: Optional[object] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._manager = model_manager
        self._qwen_chat = qwen_chat
        self._classifier_override = classifier

    def _get_classifier(self) -> object:
        if self._classifier_override is not None:
            return self._classifier_override
        if self._manager is None:
            raise RuntimeError("ClassificationService requires model_manager or classifier")
        return self._manager.get_classifier()

    def _chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_new_tokens: int = 150,
        deterministic: bool = False,
    ) -> str:
        if self._qwen_chat is not None:
            return self._qwen_chat.chat(
                system_prompt,
                user_prompt,
                max_new_tokens=max_new_tokens,
                deterministic=deterministic,
            )
        if self._manager is None:
            raise RuntimeError("ClassificationService requires model_manager or qwen_chat")
        return self._qwen_generate(
            system_prompt,
            user_prompt,
            max_new_tokens=max_new_tokens,
            deterministic=deterministic,
        )

    def _qwen_generate(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_new_tokens: int,
        deterministic: bool,
    ) -> str:
        assert self._manager is not None
        import torch

        tokenizer, model = self._manager.get_qwen_text()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        text = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = tokenizer([text], return_tensors="pt").to(model.device)
        gen_kwargs = {
            "max_new_tokens": max_new_tokens,
            "do_sample": not deterministic,
        }
        if not deterministic:
            gen_kwargs["temperature"] = 0.7
        with torch.inference_mode():
            output_ids = model.generate(**inputs, **gen_kwargs)
        generated = output_ids[0][inputs["input_ids"].shape[-1] :]
        return tokenizer.decode(generated, skip_special_tokens=True).strip()

    def classify_user_prompt(self, user_prompt: str) -> ClassificationLabel:
        classifier = self._get_classifier()
        result = classifier(user_prompt, list(PROMPT_LABELS))  # type: ignore[operator]
        top_label = result["labels"][0]
        top_score = float(result["scores"][0])
        logger.debug("classify top_label=%s score=%.3f", top_label, top_score)
        if top_score < self.settings.classify_threshold:
            return ClassificationLabel.NONE
        try:
            return ClassificationLabel(top_label)
        except ValueError:
            logger.warning("Unknown classifier label %r — treating as unsupported", top_label)
            return ClassificationLabel.NONE

    def check_furniture_prompt(self, user_prompt: str) -> Tuple[bool, str]:
        """Subject blacklist + binary furniture guard (notebook behavior)."""
        lowered = user_prompt.lower()
        for word in NON_FURNITURE_SUBJECTS:
            if re.search(rf"\b{re.escape(word)}\b", lowered):
                return False, (
                    f"Sorry, I can only generate furniture-only images — "
                    f"no {word}s allowed in the scene!"
                )

        classifier = self._get_classifier()
        result = classifier(user_prompt, ["furniture", "not furniture"])  # type: ignore[operator]
        top_label = result["labels"][0]
        top_score = float(result["scores"][0])
        logger.debug("furniture-guard top_label=%s score=%.3f", top_label, top_score)
        if top_label == "furniture" and top_score >= self.settings.furniture_guard_threshold:
            return True, ""
        return False, (
            "Sorry, I can only generate furniture images — try describing a chair, "
            "table, sofa, or similar piece on its own."
        )

    def check_has_specifications(self, user_prompt: str) -> bool:
        system_prompt = (
            "You are a strict classifier. The user will give you a furniture image prompt. "
            "Decide if it already contains concrete specifications such as material, "
            "dimensions, color, shape, or style details (not just the furniture type alone). "
            "Reply with EXACTLY one word: YES or NO."
        )
        answer = self._chat(
            system_prompt, user_prompt, max_new_tokens=5, deterministic=True
        )
        return answer.strip().upper().startswith("YES")

    def check_has_rearrangement(self, user_prompt: str) -> bool:
        system_prompt = (
            "You are a strict classifier. The user prompt is about rearranging "
            "furniture/items in an image. Decide if it already describes a SPECIFIC "
            "rearrangement (e.g. move sofa to the left, swap table and chairs, place "
            "lamp on desk). Reply with EXACTLY one word: YES or NO."
        )
        answer = self._chat(
            system_prompt, user_prompt, max_new_tokens=5, deterministic=True
        )
        return answer.strip().upper().startswith("YES")

    def check_has_edit_instruction(self, user_prompt: str) -> bool:
        system_prompt = (
            "You are a strict classifier. The user prompt is about editing a furniture "
            "image. Decide if it already contains a concrete edit instruction "
            "(color change, material, add/remove part, style change, etc.). "
            "Reply with EXACTLY one word: YES or NO."
        )
        answer = self._chat(
            system_prompt, user_prompt, max_new_tokens=5, deterministic=True
        )
        return answer.strip().upper().startswith("YES")

    def generate_ask_for_specs_message(self) -> str:
        system_prompt = (
            "You are a friendly assistant for a furniture image generator. "
            "Write a short, warm message (1-2 sentences) asking the user if they'd like to "
            "provide more specific details about the furniture (material, color, dimensions, "
            "style) to get a better result. Make clear it's optional."
        )
        return self._chat(
            system_prompt,
            "Ask the user for optional furniture specifications.",
            max_new_tokens=60,
        )

    def generate_ask_for_rearrangement_message(self) -> str:
        system_prompt = (
            "You are a friendly assistant. Write 1-2 short sentences asking the user "
            "to describe the specific rearrangement they want (positions, what moves where)."
        )
        return self._chat(
            system_prompt, "Ask for a specific rearrangement.", max_new_tokens=60
        )

    def generate_ask_for_edit_message(self) -> str:
        system_prompt = (
            "You are a friendly assistant. Write 1-2 short sentences asking the user "
            "what edit they want on the furniture image (color, material, style, etc.)."
        )
        return self._chat(
            system_prompt, "Ask for the edit instruction.", max_new_tokens=60
        )

    def generate_confirmation_message(self, with_specs: bool) -> str:
        system_prompt = (
            "You are a friendly assistant for a furniture image generator. "
            "Write a short, warm message (1 sentence) telling the user their image "
            "is being generated now."
        )
        user_hint = (
            "The user provided detailed specifications."
            if with_specs
            else (
                "The user chose not to provide extra specifications and wants "
                "the original prompt used."
            )
        )
        return self._chat(system_prompt, user_hint, max_new_tokens=40)

    @staticmethod
    def is_decline_response(user_response: str) -> bool:
        """True if the user declined optional specs (whole-phrase / token-safe)."""
        text = user_response.strip().lower()
        if not text:
            return False
        if text in DECLINE_PHRASES:
            return True
        # Multi-word phrases as substrings only when bounded loosely by punctuation
        for phrase in DECLINE_PHRASES:
            if " " in phrase and phrase in text:
                return True
        # Single-token exact match against first token (e.g. "no.")
        first = re.split(r"[\s,.;!?]+", text)[0]
        return first in {"no", "nah", "skip"}
