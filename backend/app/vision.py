"""Vision-model plug-in (OpenRouter Responses API). Any failure returns None, never a guess."""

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
RESPONSES_URL = "https://openrouter.ai/api/v1/responses"
MAX_REPLY_CHARS = 64
PROMPT = (
    "This is a cropped image of one field of an invoice: the {label}. "
    "Reply with ONLY the value exactly as printed, nothing else. "
    "If you cannot read it with certainty, reply with exactly UNKNOWN. Do not guess."
)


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
            ok, png = cv2.imencode(".png", image)
            if not ok:
                return None
            data_url = "data:image/png;base64," + base64.b64encode(png.tobytes()).decode()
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
        text = text.strip()
        if not text or text.upper() == "UNKNOWN" or len(text) > MAX_REPLY_CHARS:
            return None
        return text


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
    """OpenRouter only when explicitly selected AND a key is set; otherwise no vision at all."""
    key = env.get("OPENROUTER_API_KEY")
    if env.get("VERIX_VISION_PROVIDER", "none").lower() != "openrouter" or not key:
        return NullVisionProvider()
    effort = env.get("VERIX_VISION_REASONING_EFFORT", "none")
    return OpenRouterVisionProvider(
        api_key=key,
        model=env.get("VERIX_VISION_MODEL") or DEFAULT_MODEL,
        client=client,
        reasoning_effort=None if effort == "omit" else effort,
    )


def classify_reply(expected: Decimal, reply: str | None) -> Literal["match", "unknown", "wrong"]:
    """Used by the model comparison script. A wrong answer is worse than 'unknown'."""
    if reply is None:
        return "unknown"
    return "match" if parse_amount(reply) == expected else "wrong"
