import json
from decimal import Decimal

import httpx
import numpy as np
import pytest

from app.recovery import NullVisionProvider
from app.vision import (
    DEFAULT_MODEL,
    OpenRouterVisionProvider,
    classify_reply,
    make_provider,
)

IMAGE = np.full((60, 300, 3), 255, dtype=np.uint8)
KEY = "sk-test-secret"


def reply_json(text):
    return {
        "output": [
            {"type": "message", "role": "assistant",
             "content": [{"type": "output_text", "text": text}]}
        ]
    }


def provider_with(handler, **kwargs):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenRouterVisionProvider(api_key=KEY, client=client, **kwargs)


def test_returns_text_from_reply_and_sends_a_well_formed_request():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=reply_json(" 25,000.00 "))

    assert provider_with(handler).read_region(IMAGE, "total") == "25,000.00"
    assert seen["url"] == "https://openrouter.ai/api/v1/responses"
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["model"] == DEFAULT_MODEL == "openai/gpt-6.1-terra"
    parts = seen["body"]["input"][0]["content"]
    assert [p["type"] for p in parts] == ["input_text", "input_image"]  # text first, then image
    assert parts[1]["image_url"].startswith("data:image/png;base64,")
    assert seen["body"]["reasoning"] == {"effort": "none"}


def test_prompt_asks_for_value_only_and_unknown_when_unsure():
    seen = {}

    def handler(request):
        seen["text"] = json.loads(request.content)["input"][0]["content"][0]["text"]
        return httpx.Response(200, json=reply_json("UNKNOWN"))

    assert provider_with(handler).read_region(IMAGE, "total") is None
    assert "ONLY" in seen["text"] and "UNKNOWN" in seen["text"]


def test_http_error_returns_none():
    assert provider_with(lambda r: httpx.Response(500, text="boom")).read_region(IMAGE, "total") is None


def test_timeout_returns_none():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    assert provider_with(handler).read_region(IMAGE, "total") is None


def test_malformed_json_returns_none():
    assert provider_with(lambda r: httpx.Response(200, text="not json")).read_region(IMAGE, "total") is None


def test_empty_output_returns_none():
    assert provider_with(lambda r: httpx.Response(200, json={"output": []})).read_region(IMAGE, "total") is None


def test_junk_long_reply_returns_none():
    long_reply = "I think the value might be " + "x" * 200
    assert provider_with(lambda r: httpx.Response(200, json=reply_json(long_reply))).read_region(IMAGE, "total") is None


def test_repr_never_contains_the_key():
    assert KEY not in repr(provider_with(lambda r: httpx.Response(200)))


def test_make_provider_without_key_is_null():
    assert isinstance(make_provider({}), NullVisionProvider)
    assert isinstance(make_provider({"VERIX_VISION_PROVIDER": "openrouter"}), NullVisionProvider)
    assert isinstance(make_provider({"OPENROUTER_API_KEY": KEY}), NullVisionProvider)


def test_make_provider_reads_model_from_env():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=reply_json("1"))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    base = {"VERIX_VISION_PROVIDER": "openrouter", "OPENROUTER_API_KEY": KEY}

    make_provider({**base, "VERIX_VISION_MODEL": "moonshotai/kimi-k3.1-pro"}, client=client).read_region(IMAGE, "total")
    make_provider(base, client=client).read_region(IMAGE, "total")
    assert bodies[0]["model"] == "moonshotai/kimi-k3.1-pro"
    assert bodies[1]["model"] == "openai/gpt-6.1-terra"


def test_reasoning_effort_can_be_overridden_or_omitted():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=reply_json("1"))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    base = {"VERIX_VISION_PROVIDER": "openrouter", "OPENROUTER_API_KEY": KEY}
    make_provider({**base, "VERIX_VISION_REASONING_EFFORT": "low"}, client=client).read_region(IMAGE, "total")
    make_provider({**base, "VERIX_VISION_REASONING_EFFORT": "omit"}, client=client).read_region(IMAGE, "total")
    assert bodies[0]["reasoning"] == {"effort": "low"}
    assert "reasoning" not in bodies[1]


@pytest.mark.parametrize(
    "reply, expected",
    [
        ("25,000.00", "match"),
        ("Rs. 25,000", "match"),
        (None, "unknown"),
        ("2,500.00", "wrong"),
        ("garbage", "wrong"),
    ],
)
def test_classify_reply(reply, expected):
    assert classify_reply(Decimal("25000"), reply) == expected
