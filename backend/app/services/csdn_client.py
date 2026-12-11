"""Client for CSDN's writing console.

CSDN has no public publishing API. Everything here was reverse engineered from
the editor bundle and is documented only in third-party notes, so the rules that
matter are written down next to the code that depends on them:

* The gateway is an Alibaba Cloud API Gateway deployment and requires an
  ``X-Ca-Signature``. The canonical string folds in ``x-ca-key`` and
  ``x-ca-nonce``, and ``X-Ca-Signature-Headers`` has to list them; miss either
  and the gateway answers ``401 HMAC signature does not match``.
* ``Content-Type`` in the signature must match the header character for
  character. The article endpoints use ``application/json; charset=UTF-8``
  (with a space); the image endpoint uses the same without the space.
* ``Description`` is capitalised on the wire. Lowercase is silently dropped and
  CSDN falls back to the opening paragraph, with no error anywhere.
* ``status`` only accepts ``0`` (online) and ``2`` (draft). ``64`` is what the
  server *reports* for a private article; sending it back creates nothing while
  still answering ``200``.
* A new article needs the ``id`` key present as an empty string. Omitting the
  key returns 500.

Because failures here are quiet, callers must read the article back instead of
trusting a 200. :meth:`CsdnClient.save_article` returns the id it got; the
publish service verifies with :meth:`CsdnClient.get_article`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

GATEWAY = "https://bizapi.csdn.net"
SAVE_PATH = "/blog-console-api/v3/mdeditor/saveArticle"
GET_PATH = "/blog-console-api/v1/editor/getArticle"
LIST_PATH = "/blog/phoenix/console/v1/article/list"
USER_PATH = "/blog-console-api/v1/user/info"
IMAGE_SIGN_PATH = "/resource-api/v1/image/direct/upload/signature"

JSON_CONTENT_TYPE = "application/json; charset=UTF-8"
IMAGE_CONTENT_TYPE = "application/json;charset=UTF-8"
SIGNATURE_HEADERS = "x-ca-key,x-ca-nonce"

# Public constants: they live in CSDN's own front-end bundle and are not tied to
# any account. Overridable so a bundle change can be patched without a release.
DEFAULT_APP_KEY = "203803574"
DEFAULT_APP_SECRET = "9znpamsyl2c7cdrr9sas0le9vbc3r6ba"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

SAVE_INTERVAL_SECONDS = 11.0
READ_INTERVAL_SECONDS = 0.3


class CsdnError(RuntimeError):
    """A request that reached CSDN and came back unhappy."""

    def __init__(self, message: str, *, code: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class CsdnAuthError(CsdnError):
    """Cookie expired, or the signature no longer matches."""


class CsdnRateLimited(CsdnError):
    """CSDN's per-account write throttle, roughly one save every ten seconds."""


@dataclass(frozen=True)
class SaveResult:
    article_id: str
    url: str
    created: bool


def build_string_to_sign(
    method: str,
    uri: str,
    *,
    accept: str = "*/*",
    content_type: str = "",
    date: str = "",
    app_key: str = DEFAULT_APP_KEY,
    nonce: str,
) -> str:
    """The canonical string, line by line. Any deviation is a 401."""
    return "\n".join(
        [
            method.upper(),
            accept,
            "",
            content_type,
            date,
            f"x-ca-key:{app_key}",
            f"x-ca-nonce:{nonce}",
            uri,
        ]
    )


def sign_request(
    method: str,
    path: str,
    *,
    query: str = "",
    accept: str = "*/*",
    content_type: str = "",
    app_key: str = DEFAULT_APP_KEY,
    app_secret: str = DEFAULT_APP_SECRET,
    nonce: str | None = None,
    timestamp: int | None = None,
) -> dict[str, str]:
    """The ``X-Ca-*`` header set for one request.

    ``uri`` inside the signature includes the query string; signing the bare
    path while sending ``?id=...`` fails with the same 401 as a bad secret.
    """
    nonce = nonce or str(uuid.uuid4())
    stamp = str(timestamp if timestamp is not None else int(time.time() * 1000))
    uri = f"{path}?{query}" if query else path
    canonical = build_string_to_sign(
        method,
        uri,
        accept=accept,
        content_type=content_type,
        app_key=app_key,
        nonce=nonce,
    )
    digest = hmac.new(app_secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256)
    return {
        "X-Ca-Key": app_key,
        "X-Ca-Nonce": nonce,
        "X-Ca-Timestamp": stamp,
        "X-Ca-Signature": base64.b64encode(digest.digest()).decode("ascii"),
        "X-Ca-Signature-Headers": SIGNATURE_HEADERS,
    }


def build_payload(
    *,
    title: str,
    markdown: str,
    html: str,
    tags: list[str],
    description: str,
    article_id: str = "",
    publish: bool = False,
    read_type: str = "public",
    categories: str = "",
    creation_statement: int = 1,
    cover_image: str = "",
) -> dict[str, Any]:
    """The ``saveArticle`` body.

    ``markdown`` and ``html`` are both required: the first is stored verbatim and
    reopened by the editor, the second is what the reading page renders. Sending
    Markdown in both makes the page show ``##`` and ``**`` literally.
    """
    payload: dict[str, Any] = {
        "id": article_id or "",
        "title": title,
        "content": html,
        "markdowncontent": markdown,
        "Description": description,
        "tags": ",".join(tags),
        "categories": categories,
        "type": "original",
        "status": 0 if publish else 2,
        "pubStatus": "publish" if publish else "draft",
        "readType": read_type,
        "level": 0,
        "authorized_status": 0,
        "source": "pc_mdeditor",
        "creation_statement": creation_statement,
        "not_auto_saved": "1",
        "is_new": 0 if article_id else 1,
    }
    if cover_image:
        payload["cover_images"] = [cover_image]
        payload["cover_type"] = 1
    return payload


class CsdnClient:
    """One account, one cookie. Reads are cheap; writes are throttled."""

    def __init__(
        self,
        cookie: str,
        *,
        app_key: str = DEFAULT_APP_KEY,
        app_secret: str = DEFAULT_APP_SECRET,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
        save_interval: float = SAVE_INTERVAL_SECONDS,
    ) -> None:
        if not cookie or not cookie.strip():
            raise CsdnAuthError("缺少 Cookie，先登录 CSDN 再从编辑器请求里复制")
        self._cookie = cookie.strip()
        self._app_key = app_key
        self._app_secret = app_secret
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=False)
        self._owns_client = client is None
        self._save_interval = save_interval
        self._last_write = 0.0

    def __enter__(self) -> CsdnClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    @property
    def cookie(self) -> str:
        return self._cookie

    def redacted(self) -> str:
        """A cookie safe to log: only the length and the account name survive."""
        return f"<cookie {len(self._cookie)} chars>"

    def _headers(self, method: str, path: str, *, query: str, content_type: str) -> dict[str, str]:
        headers = {
            "Accept": "*/*",
            "User-Agent": USER_AGENT,
            "Referer": "https://editor.csdn.net/md/",
            "Origin": "https://editor.csdn.net",
            "Cookie": self._cookie,
            **sign_request(
                method,
                path,
                query=query,
                content_type=content_type,
                app_key=self._app_key,
                app_secret=self._app_secret,
            ),
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _parse(self, response: httpx.Response) -> Any:
        body = response.text.strip()
        if not body.startswith("{"):
            # bizapi answers a missing path with an openresty 404 page; the body
            # shape, not the status code, is what tells us the endpoint moved.
            raise CsdnError(
                f"接口返回的不是 JSON（HTTP {response.status_code}），通常意味着该接口已下线或路径变更"
            )
        try:
            envelope = json.loads(body)
        except json.JSONDecodeError as error:  # pragma: no cover - defensive
            raise CsdnError(f"响应无法解析：{error}") from error

        code = envelope.get("code")
        message = str(envelope.get("msg") or envelope.get("message") or "")
        if response.status_code == 401 or "HMAC signature" in message:
            raise CsdnAuthError(
                "CSDN 拒绝了签名或登录态（Cookie 过期，或签名算法已变）", code=response.status_code
            )
        if "频繁" in message:
            raise CsdnRateLimited(message or "请求过于频繁", code=code, retryable=True)
        if code not in (200, None) or response.status_code >= 400:
            raise CsdnError(
                message or f"CSDN 返回 {code or response.status_code}",
                code=code or response.status_code,
            )
        return envelope.get("data")

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: str = "",
        json_body: dict[str, Any] | None = None,
        write: bool = False,
        content_type: str | None = None,
    ) -> Any:
        if write and self._save_interval > 0:
            wait = self._save_interval - (time.monotonic() - self._last_write)
            if wait > 0:
                time.sleep(wait)

        if content_type is None:
            content_type = JSON_CONTENT_TYPE if json_body is not None else ""
        # The URI is assembled here rather than through ``params=`` so that the
        # bytes on the wire are exactly the bytes that were signed. httpx would
        # re-encode the query string and the gateway would answer 401.
        url = f"{GATEWAY}{path}" + (f"?{query}" if query else "")
        response = self._client.request(
            method,
            url,
            content=json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            if json_body is not None
            else None,
            headers=self._headers(method, path, query=query, content_type=content_type),
        )
        if write:
            self._last_write = time.monotonic()
        return self._parse(response)

    def me(self) -> dict[str, Any]:
        """Cheapest way to tell whether the cookie is still alive."""
        data = self._request("GET", USER_PATH)
        return data if isinstance(data, dict) else {}

    def save_article(self, payload: dict[str, Any]) -> SaveResult:
        data = self._request("POST", SAVE_PATH, json_body=payload, write=True)
        if isinstance(data, dict):
            article_id = str(data.get("id") or data.get("articleId") or "")
            url = str(data.get("url") or "")
            if not article_id:
                raise CsdnError("保存成功但没有返回文章 id，无法读回校验")
            return SaveResult(article_id=article_id, url=url, created=not payload.get("id"))
        if data == "成功" and payload.get("id"):
            return SaveResult(article_id=str(payload["id"]), url="", created=False)
        raise CsdnError(f"保存返回了意外内容：{data!r}")

    def get_article(self, article_id: str) -> dict[str, Any]:
        data = self._request("GET", GET_PATH, query=f"id={article_id}")
        if not isinstance(data, dict):
            raise CsdnError("读取文章返回了意外内容")
        return data

    def list_articles(self, *, page: int = 1, size: int = 20) -> list[dict[str, Any]]:
        data = self._request("GET", LIST_PATH, query=f"page={page}&size={size}")
        if not isinstance(data, dict):
            return []
        items = data.get("list")
        return items if isinstance(items, list) else []

    def article_url(self, username: str, article_id: str) -> str:
        return f"https://blog.csdn.net/{username}/article/details/{article_id}"

    def upload_image(self, data: bytes, suffix: str, *, kind: str = "body") -> str:
        """Two-step upload: ask for a policy, then post the bytes to the storage host.

        Unverified against a live account. The body and cover channels use
        different ``appName`` values, and mixing them uploads the file
        successfully while leaving it invisible in the article.
        """
        suffix = suffix.lower().lstrip(".").split("?")[0]
        if suffix not in {"jpg", "jpeg", "png", "gif", "webp", "bmp"}:
            raise CsdnError(f"CSDN 不接受 .{suffix} 格式的图片")

        app_name = "direct_blog" if kind == "body" else "direct_blog_coverimage"
        template = "standard" if kind == "body" else ""
        credentials = self._request(
            "POST",
            IMAGE_SIGN_PATH,
            json_body={"appName": app_name, "imageTemplate": template, "imageSuffix": suffix},
            # This endpoint signs without the space; the article ones sign with it.
            content_type=IMAGE_CONTENT_TYPE,
        )
        if not isinstance(credentials, dict):
            raise CsdnError("图片上传凭据格式异常")

        required = (
            "provider",
            "host",
            "accessId",
            "policy",
            "signature",
            "callbackUrl",
            "callbackBody",
            "callbackBodyType",
            "filePath",
        )
        missing = [key for key in required if not credentials.get(key)]
        if missing:
            raise CsdnError(f"图片上传凭据缺字段：{', '.join(missing)}")

        fields: dict[str, str] = {
            "key": str(credentials["filePath"]),
            "policy": str(credentials["policy"]),
            "signature": str(credentials["signature"]),
            "callbackBody": str(credentials["callbackBody"]),
            "callbackBodyType": str(credentials["callbackBodyType"]),
        }
        if credentials["provider"] == "obs":
            fields["AccessKeyId"] = str(credentials["accessId"])
            fields["callbackUrl"] = str(credentials["callbackUrl"])
        else:
            fields["OSSAccessKeyId"] = str(credentials["accessId"])
            fields["callback"] = str(credentials["callbackUrl"])

        for key, value in (credentials.get("customParam") or {}).items():
            fields[f"x:{key}"] = str(value)

        host = str(credentials["host"]).rstrip("/")
        response = self._client.post(
            host,
            data=fields,
            files={"file": (f"image.{suffix}", data, f"image/{suffix}")},
            timeout=120.0,
        )
        if response.status_code >= 400:
            raise CsdnError(f"图片直传失败：HTTP {response.status_code} {response.text[:200]}")
        try:
            body = response.json()
        except ValueError as error:
            raise CsdnError("图片直传返回的不是 JSON") from error

        payload = body.get("data") if isinstance(body.get("data"), dict) else body
        url = payload.get("imageUrl") or body.get("imageUrl")
        if not url:
            raise CsdnError("图片上传成功但没有返回 imageUrl")
        return str(url)
