import json

import httpx
import pytest

from app.pipeline.overview_model import ApiTextModel, OverviewModelError


def _model(handler, **kwargs) -> ApiTextModel:
    return ApiTextModel(
        base_url="https://api.example.com/v1",
        api_key="test-key",
        model="test-model",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        **kwargs,
    )


def _chat(content: str, finish: str = "stop", usage: dict | None = None) -> dict:
    return {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": usage or {},
    }


def test_reasoning_model_that_exhausts_the_budget_gets_a_bigger_one():
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload["max_tokens"])
        if len(seen) == 1:
            return httpx.Response(
                200,
                json=_chat("", "length", {"completion_tokens": 4_000, "completion_tokens_details": {"reasoning_tokens": 4_000}}),
            )
        return httpx.Response(200, json=_chat("导读正文"))

    assert _model(handler).complete(system="s", user="u", max_tokens=1_000) == "导读正文"
    assert seen == [1_000, 2_000]


def test_empty_content_without_truncation_names_the_cause():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_chat("", "stop", {"completion_tokens": 3, "completion_tokens_details": {"reasoning_tokens": 3}}),
        )

    with pytest.raises(OverviewModelError) as caught:
        _model(handler).complete(system="s", user="u", max_tokens=1_000)

    message = str(caught.value)
    assert "finish_reason=stop" in message
    assert "思考 3 tokens" in message
    assert "REASONING_EFFORT" in message


def test_invalid_key_fails_without_retrying():
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, json={"error": "bad key"})

    with pytest.raises(OverviewModelError) as caught:
        _model(handler).complete(system="s", user="u", max_tokens=100)

    assert not caught.value.retryable
    assert "密钥无效" in str(caught.value)
    assert len(calls) == 1


def test_rate_limit_is_retried():
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, json={"error": "slow down"})
        return httpx.Response(200, json=_chat("ok"))

    assert _model(handler, max_attempts=2).complete(system="s", user="u", max_tokens=100) == "ok"
    assert len(calls) == 2


def test_reasoning_effort_is_sent_when_configured():
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json=_chat("ok"))

    _model(handler, reasoning_effort="low").complete(system="s", user="u", max_tokens=100)
    assert payloads[0]["reasoning_effort"] == "low"
    assert payloads[0]["messages"][1]["content"] == "u"


def test_reasoning_effort_is_omitted_when_blank():
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json=_chat("ok"))

    _model(handler, reasoning_effort="").complete(system="s", user="u", max_tokens=100)
    assert "reasoning_effort" not in payloads[0]
