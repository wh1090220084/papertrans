"""Transport layer for overview generation.

One OpenAI-compatible chat-completions adapter, plus a fake for tests. Everything
above this module (prompt building, verification, assembly) is model-agnostic, so a
second backend is one more class implementing ``TextModel``.
"""

from time import sleep
from typing import Any, Protocol

import httpx

MAX_OUTPUT_BUDGET = 32_000


class OverviewModelError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class TextModel(Protocol):
    def complete(self, *, system: str, user: str, max_tokens: int) -> str: ...


class ApiTextModel:
    """Chat-completions client with the retry policy the design specifies."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 120.0,
        max_attempts: int = 2,
        reasoning_effort: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self.reasoning_effort = reasoning_effort.strip()
        self._client = client

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=httpx.Timeout(self.timeout, connect=15.0),
                follow_redirects=True,
            )
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def complete(self, *, system: str, user: str, max_tokens: int) -> str:
        budget = max(1, max_tokens)
        while True:
            body = self._request(system=system, user=user, max_tokens=budget)
            try:
                choice = body["choices"][0]
                message = choice["message"]
            except (KeyError, IndexError, TypeError) as exc:
                raise OverviewModelError("模型返回内容无法解析", retryable=False) from exc

            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()

            finish_reason = choice.get("finish_reason")
            usage = body.get("usage") or {}
            # A reasoning model can spend the entire output budget thinking and then
            # return an empty message. Treating that as "empty content" and retrying
            # with the same budget reproduces the same failure, so double the budget
            # instead and only give up when there is no room left.
            if finish_reason == "length" and budget < MAX_OUTPUT_BUDGET:
                budget = min(MAX_OUTPUT_BUDGET, budget * 2)
                continue
            reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
            raise OverviewModelError(
                "模型返回了空内容"
                f"（finish_reason={finish_reason}，输出 {usage.get('completion_tokens')} tokens"
                + (f"，其中思考 {reasoning} tokens" if reasoning else "")
                + "）。可以调低 PAPERTRANS_OVERVIEW_REASONING_EFFORT，或换一个非推理模型。",
                retryable=False,
            )

    def _request(self, *, system: str, user: str, max_tokens: int) -> dict:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        headers = {
            "authorization": f"Bearer {self.api_key}",
            "content-type": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(self.max_attempts):
            try:
                response = self._http().post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
            except httpx.HTTPError as exc:
                last_error = OverviewModelError(f"网络请求失败：{exc}", retryable=True)
                if attempt + 1 < self.max_attempts:
                    sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc

            if response.status_code in {401, 403}:
                raise OverviewModelError(
                    "接口密钥无效或没有权限，请检查 PAPERTRANS_OVERVIEW_API_KEY",
                    retryable=False,
                )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = OverviewModelError(
                    f"模型服务暂时不可用（HTTP {response.status_code}）",
                    retryable=True,
                )
                if attempt + 1 < self.max_attempts:
                    sleep(3.0 * (attempt + 1))
                    continue
                raise last_error
            if response.status_code >= 400:
                detail = response.text[:300].strip()
                raise OverviewModelError(
                    f"模型服务返回错误（HTTP {response.status_code}）：{detail}",
                    retryable=False,
                )

            try:
                parsed = response.json()
            except ValueError as exc:
                raise OverviewModelError("模型返回内容无法解析", retryable=False) from exc
            if not isinstance(parsed, dict):
                raise OverviewModelError("模型返回内容无法解析", retryable=False)
            return parsed
        raise last_error or OverviewModelError("模型调用失败", retryable=False)


class FakeTextModel:
    """Returns canned text; used by tests and by the inert ``off`` backend."""

    def __init__(self, responder) -> None:
        self.responder = responder
        self.prompts: list[str] = []

    def complete(self, *, system: str, user: str, max_tokens: int) -> str:
        self.prompts.append(user)
        result = self.responder(system=system, user=user, max_tokens=max_tokens)
        return result
