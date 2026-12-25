"""One question to a text model, with the key the person (or the server) set up for the vision step.

The default models are FREE ones. A key is used for this call only and never logged; provider addresses are fixed.
"""

import time

import httpx

from app.vision import (
    DEFAULT_MODEL, NVIDIA_DEFAULT_MODEL, NVIDIA_URL, NvidiaVisionProvider, OpenRouterVisionProvider, VisionProvider, _problem,
)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
FREE_MODELS = ("nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-31b-it:free")  # the second when the first is busy
MAX_REPLY = 4000
TIMEOUT = 60.0
RETRY_AFTER = 1.0


def usable(provider: VisionProvider) -> bool:
    return isinstance(provider, (OpenRouterVisionProvider, NvidiaVisionProvider))


def ask(provider: VisionProvider, system: str, user: str, client: httpx.Client | None = None) -> tuple[str | None, str | None]:
    """(the reply, or None) and (why not, a fixed sentence without the key or the provider's text)."""
    body: dict = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0, "max_tokens": 900, "stream": False,
    }
    if isinstance(provider, OpenRouterVisionProvider):
        url = OPENROUTER_URL
        chosen = provider.model != DEFAULT_MODEL  # a model the person picked is theirs to pay for; else the free ones
        body |= {"model": provider.model} if chosen else {"model": FREE_MODELS[0], "models": list(FREE_MODELS)}
        body["reasoning"] = {"enabled": False}
    elif isinstance(provider, NvidiaVisionProvider):
        url = NVIDIA_URL
        body |= {"model": provider.model or NVIDIA_DEFAULT_MODEL, "chat_template_kwargs": {"enable_thinking": False}}
    else:
        return None, "no AI key is set"
    try:
        for last in (False, True):
            response = (client or httpx).post(
                url, json=body, headers={"Authorization": f"Bearer {provider._api_key}"}, timeout=TIMEOUT)
            if last or response.status_code not in (502, 503, 504):
                break
            time.sleep(RETRY_AFTER)  # a free service is busy for a moment now and then
        response.raise_for_status()
        text = response.json()["choices"][0]["message"]["content"]
    except Exception as exc:  # network, HTTP, JSON or shape errors all mean "no answer"
        return None, _problem(exc)
    text = text.strip() if isinstance(text, str) else ""
    return (text, None) if 0 < len(text) <= MAX_REPLY else (None, "the provider's reply could not be used")
