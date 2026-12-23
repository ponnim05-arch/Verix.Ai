import json
from decimal import Decimal

import httpx
import numpy as np
import pytest

from app.recovery import NullVisionProvider
from app.vision import (
    DEFAULT_MODEL,
    NVIDIA_DEFAULT_MODEL,
    NvidiaVisionProvider,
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
    assert seen["body"]["model"] == DEFAULT_MODEL == "qwen/qwen4-35b-a3b"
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
    assert bodies[1]["model"] == "qwen/qwen4-35b-a3b"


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


# --- NVIDIA hosted API (OpenAI-style chat completions) ---

NVIDIA_KEY = "nvapi-test-secret"


def chat_json(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def nvidia_with(handler, **kwargs):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return NvidiaVisionProvider(api_key=NVIDIA_KEY, client=client, **kwargs)


def test_nvidia_sends_a_chat_completions_request_with_the_image_inline():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=chat_json(" 25,000.00 "))

    assert nvidia_with(handler).read_region(IMAGE, "total") == "25,000.00"
    assert seen["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert seen["auth"] == f"Bearer {NVIDIA_KEY}"
    assert seen["body"]["model"] == NVIDIA_DEFAULT_MODEL == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    # this model reasons by default, which would use up the 64 reply tokens before any value appears
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen["body"]["stream"] is False
    parts = seen["body"]["messages"][0]["content"]
    assert [p["type"] for p in parts] == ["text", "image_url"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "UNKNOWN" in parts[0]["text"] and "total" in parts[0]["text"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="boom"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json=chat_json(None)),
        httpx.Response(200, json=chat_json("UNKNOWN")),
        httpx.Response(200, json=chat_json("I think it is " + "x" * 200)),
    ],
)
def test_nvidia_failures_and_junk_return_none(response):
    assert nvidia_with(lambda r: response).read_region(IMAGE, "total") is None


def test_nvidia_timeout_returns_none():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    assert nvidia_with(handler).read_region(IMAGE, "total") is None


def test_nvidia_repr_never_contains_the_key():
    assert NVIDIA_KEY not in repr(nvidia_with(lambda r: httpx.Response(200)))


def test_make_provider_selects_nvidia_only_when_chosen_and_keyed():
    assert isinstance(make_provider({"VERIX_VISION_PROVIDER": "nvidia"}), NullVisionProvider)
    assert isinstance(make_provider({"NVIDIA_API_KEY": NVIDIA_KEY}), NullVisionProvider)
    chosen = make_provider({"VERIX_VISION_PROVIDER": "nvidia", "NVIDIA_API_KEY": NVIDIA_KEY})
    assert isinstance(chosen, NvidiaVisionProvider)
    # the other provider's key must not be picked up
    wrong_key = {"VERIX_VISION_PROVIDER": "nvidia", "OPENROUTER_API_KEY": KEY}
    assert isinstance(make_provider(wrong_key), NullVisionProvider)


def test_make_provider_nvidia_reads_model_from_env():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=chat_json("1"))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    env = {"VERIX_VISION_PROVIDER": "nvidia", "NVIDIA_API_KEY": NVIDIA_KEY}
    make_provider({**env, "VERIX_VISION_MODEL": "meta/llama-4-maverick-17b-128e-instruct"}, client=client).read_region(IMAGE, "total")
    assert bodies[0]["model"] == "meta/llama-4-maverick-17b-128e-instruct"


# --- a rejected key must be reported, without ever echoing the key or the provider's body ---

@pytest.mark.parametrize(
    "make, response, expected",
    [
        (provider_with, httpx.Response(401, text="bad key"), "rejected"),
        (provider_with, httpx.Response(403, text="forbidden"), "rejected"),
        (provider_with, httpx.Response(402, text="no credit"), "credit"),
        (provider_with, httpx.Response(429, text="slow down"), "credit"),
        (provider_with, httpx.Response(500, text="boom"), "HTTP 500"),
        (nvidia_with, httpx.Response(401, text="bad key"), "rejected"),
        (nvidia_with, httpx.Response(429, text="slow down"), "credit"),
        (nvidia_with, httpx.Response(502, text="gateway"), "HTTP 502"),
    ],
)
def test_providers_say_why_a_call_failed(make, response, expected):
    value, problem = make(lambda r: response).read_region_ex(IMAGE, "total")
    assert value is None
    assert expected in problem
    assert KEY not in problem and NVIDIA_KEY not in problem and "body" not in problem


@pytest.mark.parametrize("make", [provider_with, nvidia_with])
def test_timeout_is_reported(make):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    value, problem = make(handler).read_region_ex(IMAGE, "total")
    assert value is None and "timed out" in problem


def test_a_model_that_cannot_read_is_not_a_provider_problem():
    ok = provider_with(lambda r: httpx.Response(200, json=reply_json("UNKNOWN")))
    assert ok.read_region_ex(IMAGE, "total") == (None, None)
    ok = nvidia_with(lambda r: httpx.Response(200, json=chat_json("UNKNOWN")))
    assert ok.read_region_ex(IMAGE, "total") == (None, None)


def test_error_collector_gathers_distinct_problems_and_still_returns_readings():
    from app.vision import ErrorCollector

    replies = iter([httpx.Response(401, text="x"), httpx.Response(401, text="x"), httpx.Response(200, json=reply_json("25,000.00"))])
    collector = ErrorCollector(provider_with(lambda r: next(replies)))
    assert collector.read_region(IMAGE, "total") is None
    assert collector.read_region(IMAGE, "tax") is None
    assert collector.read_region(IMAGE, "total") == "25,000.00"
    assert len(collector.errors) == 1 and "rejected" in collector.errors[0]


def test_error_collector_works_with_providers_that_have_no_diagnostics():
    from app.vision import ErrorCollector

    collector = ErrorCollector(NullVisionProvider())
    assert collector.read_region(IMAGE, "total") is None
    assert collector.errors == []
