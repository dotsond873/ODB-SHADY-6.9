"""OpenAI-compatible chat-completions adapter using only the standard library."""
from __future__ import annotations

import json
import logging
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


Transport = Callable[[str, dict[str, str], bytes, float], bytes]


def _urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> bytes:
    request = Request(url, data=body, headers=headers, method="POST")
    with urlopen(request, timeout=timeout) as response:
        return response.read()


class OpenAICompatibleProvider:
    """Connects to a chat-completions endpoint compatible with the OpenAI API shape.

    Works with hosted providers and compatible self-hosted endpoints. This adapter
    does not imply that a particular vendor or model is included or free.
    """

    def __init__(
        self,
        *,
        name: str,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 45.0,
        transport: Transport | None = None,
        supports_vision: bool = False,
    ) -> None:
        if not name.strip():
            raise ValueError("Provider name is required.")
        if not model.strip():
            raise ValueError("Model name is required.")
        if not api_key.strip():
            raise ValueError("API key is required.")
        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero.")
        self.name = name.strip()
        self.model = model.strip()
        self._api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.supports_vision = supports_vision
        self._transport = transport or _urllib_transport

    def complete(self, *, system_prompt: str, messages: list[dict[str, Any]]) -> str:
        if not isinstance(system_prompt, str) or not system_prompt.strip():
            raise ValueError("System prompt cannot be empty.")
        normalized: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for item in messages:
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                raise ValueError("Messages must contain user or assistant roles.")
            content = item.get("content")
            if not isinstance(content, str) and not (
                self.supports_vision and isinstance(content, list)
                and all(isinstance(part, dict) and part.get("type") in {"text", "image_url"} for part in content)
            ):
                raise ValueError("Message content must be text or supported vision content.")
            normalized.append({"role": item["role"], "content": content})

        payload = json.dumps({"model": self.model, "messages": normalized}).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ODB-SHADY/6.9",
        }
        try:
            raw = self._transport(
                f"{self.base_url}/chat/completions", headers, payload, self.timeout
            )
        except HTTPError as exc:
            detail = "Error response unavailable"
            try:
                error_data = json.loads(exc.read(16384))
                error = error_data.get("error", {})
                if isinstance(error, dict):
                    detail = json.dumps({
                        field: error.get(field)
                        for field in ("code", "type", "message")
                    })
                # Redact credentials and any echoed conversation text.
                for sensitive in [self._api_key, system_prompt] + [
                    item["content"] for item in messages if isinstance(item.get("content"), str)
                ]:
                    if sensitive:
                        detail = detail.replace(sensitive, "[redacted]")
                        detail = detail.replace(
                            json.dumps(sensitive)[1:-1], "[redacted]"
                        )
            except (OSError, ValueError, AttributeError, TypeError):
                pass
            logging.warning(
                "Model provider %s returned HTTP %s; detail: %s",
                self.name, exc.code, detail[:2000],
            )
            raise RuntimeError(f"Model provider returned HTTP {exc.code}.") from None
        except URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, TimeoutError):
                raise TimeoutError("Model provider request timed out.") from None
            raise RuntimeError("Could not reach the model provider.") from None
        except TimeoutError:
            raise TimeoutError("Model provider request timed out.") from None
        except Exception as exc:
            raise RuntimeError(
                f"Model provider transport failed ({type(exc).__name__})."
            ) from None

        try:
            data = json.loads(raw.decode("utf-8"))
            answer = data["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError):
            raise RuntimeError("Model provider returned an invalid chat-completions response.") from None
        if not isinstance(answer, str) or not answer.strip():
            raise RuntimeError("Model provider returned an empty response.")
        return answer.strip()
