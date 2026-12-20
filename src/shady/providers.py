"""Provider contracts and deterministic multi-model routing."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol, Sequence


class ModelProvider(Protocol):
    """A model adapter must expose a stable name and a text completion method."""

    name: str

    def complete(self, *, system_prompt: str, messages: list[dict[str, Any]]) -> str:
        ...


@dataclass
class ModelRouter:
    """Routes a request to a selected provider or an ordered fallback chain."""

    providers: Sequence[ModelProvider]

    def __post_init__(self) -> None:
        if not self.providers:
            raise ValueError("At least one model provider must be configured.")
        names = [provider.name for provider in self.providers]
        if len(names) != len(set(names)):
            raise ValueError("Provider names must be unique.")

    @property
    def available_models(self) -> list[str]:
        return [provider.name for provider in self.providers]

    def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        preferred: str | None = None,
    ) -> str:
        answer, _ = self.complete_with_provider(system_prompt=system_prompt, messages=messages, preferred=preferred)
        return answer

    def complete_with_provider(
        self, *, system_prompt: str, messages: list[dict[str, Any]], preferred: str | None = None
    ) -> tuple[str, str]:
        """Return the answer and the provider that actually completed it."""
        has_images = any(
            isinstance(item.get("content"), list)
            and any(isinstance(part, dict) and part.get("type") == "image_url" for part in item["content"])
            for item in messages
        )
        ordered = list(self.providers)
        if has_images:
            ordered = [provider for provider in ordered if getattr(provider, "supports_vision", False)]
            if not ordered:
                raise RuntimeError("Image understanding is not configured. Add a vision-capable provider such as Gemini.")
        if preferred:
            selected = [provider for provider in ordered if provider.name == preferred]
            if not selected:
                raise ValueError(f"Unknown model provider: {preferred}")
            ordered = selected + [p for p in ordered if p.name != preferred]

        failures: list[str] = []
        for provider in ordered:
            try:
                answer = provider.complete(
                    system_prompt=system_prompt,
                    messages=messages,
                )
                if not isinstance(answer, str) or not answer.strip():
                    raise RuntimeError("Provider returned an empty response.")
                logging.warning("Shady chat provider succeeded: %s", provider.name)
                return answer.strip(), provider.name
            except Exception as exc:
                logging.warning("Shady chat provider failed: %s (%s)", provider.name, type(exc).__name__)
                failures.append(f"{provider.name}: {type(exc).__name__}: {exc}")

        raise RuntimeError(
            "All configured model providers failed. " + " | ".join(failures)
        )
