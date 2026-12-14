"""Vision-model plug-ins (OpenRouter Responses API, NVIDIA chat completions).

Any failure returns None, never a guess. API keys come only from the environment.
"""

import base64
from collections.abc import Mapping
from decimal import Decimal
from typing import Literal

import cv2
import httpx
import numpy as np

from app.money import parse_amount
from app.recovery import NullVisionProvider, VisionProvider

DEFAULT_MODEL = "openai/gpt-6.1-terra"
NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-nano-12b-v2-vl"
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
RESPONSES_URL = "https://openrouter.ai/api/v1/responses"
MAX_REPLY_CHARS = 64
PROMPT = (
    "This is a cropped image of one field of an invoice: the {label}. "
    "Reply with ONLY the value exactly as printed, nothing else. "
    "If you cannot read it with certainty, reply with exactly UNKNOWN. Do not guess."
)


def _data_url(image: np.ndarray) -> str | None:
    ok, png = cv2.imencode(".png", image)
    if not ok:
        return None
    return "data:image/png;base64," + base64.b64encode(png.tobytes()).decode()


def _usable(text: str | None) -> str | None:
    """A reply is a reading only if it is short, non-empty and not UNKNOWN."""
    text = (text or "").strip()
    if not text or text.upper() == "UNKNOWN" or len(text) > MAX_REPLY_CHARS:
        return None
    return text


class OpenRouterVisionProvider:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
        reasoning_effort: str | None = "none",
    ):
        self._api_key = api_key
        self.model = model
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort
        self._client = client or httpx.Client()

    def __repr__(self) -> str:
        return f"OpenRouterVisionProvider(model={self.model!r})"

    def read_region(self, image: np.ndarray, field: str) -> str | None:
        try:
            data_url = _data_url(image)
            if data_url is None:
                return None
            body: dict = {
                "model": self.model,
                "input": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": PROMPT.format(label=field.replace("_", " "))},
                            {"type": "input_image", "image_url": data_url},
                        ],
                    }
                ],
                "max_output_tokens": 64,
            }
            if self.reasoning_effort:
                body["reasoning"] = {"effort": self.reasoning_effort}
            response = self._client.post(
                RESPONSES_URL,
                json=body,
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=self.timeout,
            )
            response.raise_for_status()
            text = _reply_text(response.json())
        except Exception:  # network, HTTP, JSON or shape errors all mean "no reading"
            return None
        return _usable(text)


class NvidiaVisionProvider:
    """NVIDIA API catalog (OpenAI-style chat completions) with the crop sent inline as base64."""

    def __init__(
        self,
        api_key: str,
        model: str = NVIDIA_DEFAULT_MODEL,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ):
        self._api_key = api_key
        self.model = model
        self.timeout = timeout
        self._client = client or httpx.Client()

    def __repr__(self) -> str:
        return f"NvidiaVisionProvider(model={self.model!r})"

    def read_region(self, image: np.ndarray, field: str) -> str | None:
        try:
            data_url = _data_url(image)
            if data_url is None:
                return None
            body = {
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": PROMPT.format(label=field.replace("_", " "))},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
                "max_tokens": 64,
                "temperature": 0,
                "stream": False,
            }
            response = self._client.post(
                NVIDIA_URL,
                json=body,
                headers={"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"},
                timeout=self.timeout,
            )
            response.raise_for_status()
            text = response.json()["choices"][0]["message"]["content"]
        except Exception:  # network, HTTP, JSON or shape errors all mean "no reading"
            return None
        return _usable(text) if isinstance(text, str) else None


def _reply_text(payload: dict) -> str:
    parts = []
    for item in payload.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                parts.append(content.get("text", ""))
    return "".join(parts)


def make_provider(env: Mapping[str, str], client: httpx.Client | None = None) -> VisionProvider:
    """A provider only when explicitly selected AND its own key is set; otherwise no vision."""
    choice = env.get("VERIX_VISION_PROVIDER", "none").lower()
    if choice == "nvidia":
        key = env.get("NVIDIA_API_KEY")
        if not key:
            return NullVisionProvider()
        return NvidiaVisionProvider(
            api_key=key, model=env.get("VERIX_VISION_MODEL") or NVIDIA_DEFAULT_MODEL, client=client
        )
    key = env.get("OPENROUTER_API_KEY")
    if choice != "openrouter" or not key:
        return NullVisionProvider()
    effort = env.get("VERIX_VISION_REASONING_EFFORT", "none")
    return OpenRouterVisionProvider(
        api_key=key,
        model=env.get("VERIX_VISION_MODEL") or DEFAULT_MODEL,
        client=client,
        reasoning_effort=None if effort == "omit" else effort,
    )


MAX_KEY_CHARS = 512
MAX_MODEL_CHARS = 200
PROVIDERS = ("none", "openrouter", "nvidia")


class InvalidVisionSettings(ValueError):
    """The provider, key or model a user supplied is unusable. Messages never contain the key."""


def provider_from_request(
    provider: str, key: str | None, model: str | None, client: httpx.Client | None = None
) -> VisionProvider:
    """Build a provider from one request's own settings. The key is used for that request only."""
    choice = (provider or "").strip().lower()
    if choice not in PROVIDERS:
        raise InvalidVisionSettings(f"Unknown vision provider. Use one of: {', '.join(PROVIDERS)}.")
    if choice == "none":
        return NullVisionProvider()
    key = (key or "").strip()
    model = (model or "").strip()
    if not key:
        raise InvalidVisionSettings(f"An API key is required for {choice}.")
    if len(key) > MAX_KEY_CHARS or not key.isprintable():
        raise InvalidVisionSettings("The API key is not valid.")
    if len(model) > MAX_MODEL_CHARS or not model.isprintable():
        raise InvalidVisionSettings("The model name is not valid.")
    key_var = "NVIDIA_API_KEY" if choice == "nvidia" else "OPENROUTER_API_KEY"
    env = {"VERIX_VISION_PROVIDER": choice, key_var: key}
    if model:
        env["VERIX_VISION_MODEL"] = model
    return make_provider(env, client=client)


def classify_reply(expected: Decimal, reply: str | None) -> Literal["match", "unknown", "wrong"]:
    """Used by the model comparison script. A wrong answer is worse than 'unknown'."""
    if reply is None:
        return "unknown"
    return "match" if parse_amount(reply) == expected else "wrong"
