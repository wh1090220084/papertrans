import base64
import hashlib
import hmac

import httpx
import pytest

from app.services.csdn_client import (
    DEFAULT_APP_SECRET,
    CsdnAuthError,
    CsdnClient,
    CsdnError,
    CsdnRateLimited,
    build_payload,
    build_string_to_sign,
)

COOKIE = "UserToken=abc; UserName=tester"


def _handler(captured: list[httpx.Request], body: dict | str, status: int = 200):
    """A transport that also re-derives the signature from the real request.

    Verifying here rather than trusting the client is the point: the signed URI
    has to include the query string, and the signed Content-Type has to match
    the header character for character.
    """

    def handle(request: httpx.Request) -> httpx.Response:
        uri = request.url.path
        if request.url.query:
            uri = f"{uri}?{request.url.query.decode()}"
        canonical = build_string_to_sign(
            request.method,
            uri,
            accept=request.headers["accept"],
            content_type=request.headers.get("content-type", ""),
            app_key=request.headers["x-ca-key"],
            nonce=request.headers["x-ca-nonce"],
        )
        expected = base64.b64encode(
            hmac.new(DEFAULT_APP_SECRET.encode(), canonical.encode(), hashlib.sha256).digest()
        ).decode()
        assert request.headers["x-ca-signature"] == expected
        assert request.headers["x-ca-signature-headers"] == "x-ca-key,x-ca-nonce"
        captured.append(request)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    return handle


def _client(captured: list[httpx.Request], body: dict | str, status: int = 200) -> CsdnClient:
    transport = httpx.MockTransport(_handler(captured, body, status))
    return CsdnClient(COOKIE, client=httpx.Client(transport=transport), save_interval=0)


def test_canonical_string_has_the_two_signed_headers():
    canonical = build_string_to_sign("POST", "/blog-console-api/v3/mdeditor/saveArticle",
                                     content_type="application/json; charset=UTF-8", nonce="n-1")
    lines = canonical.split("\n")
    assert lines[0] == "POST"
    assert lines[1] == "*/*"
    assert lines[2] == ""
    assert lines[3] == "application/json; charset=UTF-8"
    assert lines[4] == ""
    assert lines[5] == "x-ca-key:203803574"
    assert lines[6] == "x-ca-nonce:n-1"
    assert lines[7] == "/blog-console-api/v3/mdeditor/saveArticle"


def test_query_string_is_part_of_the_signed_uri():
    captured: list[httpx.Request] = []
    with _client(captured, {"code": 200, "data": {"id": 42, "status": 2}}) as client:
        client.get_article("42")
    assert captured[0].url.query.decode() == "id=42"


def test_save_article_returns_the_new_id():
    captured: list[httpx.Request] = []
    body = {"code": 200, "data": {"id": 12345, "url": "https://blog.csdn.net/tester/article/details/12345"}}
    with _client(captured, body) as client:
        payload = build_payload(
            title="标题", markdown="# 标题", html="<h1>标题</h1>", tags=["a"], description="摘要"
        )
        result = client.save_article(payload)
    assert result.article_id == "12345"
    assert result.created is True
    assert result.url.endswith("12345")


def test_updating_an_article_answers_with_a_bare_success_string():
    captured: list[httpx.Request] = []
    with _client(captured, {"code": 200, "data": "成功"}) as client:
        payload = build_payload(
            title="标题", markdown="m", html="<p>m</p>", tags=["a"], description="d", article_id="999"
        )
        result = client.save_article(payload)
    assert result.article_id == "999"
    assert result.created is False


def test_payload_keeps_the_capital_description_and_only_draft_status():
    payload = build_payload(
        title="标题", markdown="m", html="<p>m</p>", tags=["a", "b"], description="摘要"
    )
    assert payload["Description"] == "摘要"
    assert "description" not in payload
    assert payload["status"] == 2
    assert payload["pubStatus"] == "draft"
    assert payload["tags"] == "a,b"
    assert payload["id"] == ""
    assert payload["source"] == "pc_mdeditor"


def test_publishing_flips_status_to_zero():
    payload = build_payload(
        title="标题", markdown="m", html="<p>m</p>", tags=["a"], description="d", publish=True
    )
    assert payload["status"] == 0
    assert payload["pubStatus"] == "publish"


def test_expired_cookie_is_reported_as_an_auth_problem():
    captured: list[httpx.Request] = []
    with _client(captured, {"code": 401, "msg": "HMAC signature does not match"}, status=401) as client:
        with pytest.raises(CsdnAuthError):
            client.list_articles()


def test_rate_limit_is_retryable_and_named():
    captured: list[httpx.Request] = []
    with _client(captured, {"code": 400, "msg": "文章频繁发布，请稍后再试"}) as client:
        with pytest.raises(CsdnRateLimited) as error:
            client.save_article({"id": ""})
    assert error.value.retryable is True


def test_a_missing_endpoint_is_detected_by_the_body_not_the_status():
    captured: list[httpx.Request] = []
    with _client(captured, "<html>404 Not Found</html>", status=404) as client:
        with pytest.raises(CsdnError) as error:
            client.list_articles()
    assert "不是 JSON" in str(error.value)


def test_rejected_field_keeps_the_server_message():
    captured: list[httpx.Request] = []
    with _client(captured, {"code": 400, "msg": "请设置文章标签"}) as client:
        with pytest.raises(CsdnError) as error:
            client.save_article({"id": ""})
    assert "标签" in str(error.value)


def test_cookie_is_required_and_never_printed():
    with pytest.raises(CsdnAuthError):
        CsdnClient("   ")
    client = CsdnClient(COOKIE)
    try:
        assert "abc" not in client.redacted()
        assert str(len(COOKIE)) in client.redacted()
    finally:
        client.close()


def test_image_upload_signs_without_the_space():
    storage: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/signature"):
            assert request.headers["content-type"] == "application/json;charset=UTF-8"
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {
                        "provider": "obs",
                        "host": "https://upload.example.com",
                        "accessId": "id",
                        "policy": "p",
                        "signature": "s",
                        "callbackUrl": "https://callback",
                        "callbackBody": "{}",
                        "callbackBodyType": "application/json",
                        "filePath": "images/x.png",
                    },
                },
            )
        storage.append(request)
        return httpx.Response(200, json={"data": {"imageUrl": "https://cdn.example.com/x.png"}})

    transport = httpx.MockTransport(handle)
    with CsdnClient(COOKIE, client=httpx.Client(transport=transport), save_interval=0) as client:
        url = client.upload_image(b"\x89PNG", "PNG")
    assert url == "https://cdn.example.com/x.png"
    # The second hop goes to object storage, which must not receive the CSDN
    # cookie or the gateway signature headers.
    assert "cookie" not in storage[0].headers
    assert "x-ca-signature" not in storage[0].headers


def test_unsupported_image_suffix_is_rejected_before_uploading():
    client = CsdnClient(COOKIE, client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))), save_interval=0)
    try:
        with pytest.raises(CsdnError):
            client.upload_image(b"x", "tiff")
    finally:
        client.close()
