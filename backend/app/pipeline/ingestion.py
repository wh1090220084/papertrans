import re
import shutil
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import httpx

MAX_PDF_BYTES = 100 * 1024 * 1024


class IngestionError(RuntimeError):
    """The source could not be fetched or read.

    Retrying re-runs the whole pipeline and downloads the same broken file again,
    so the worker must not treat this as transient.
    """

    retryable = False


@dataclass(frozen=True)
class IngestedPaper:
    title: str
    pdf_path: Path
    canonical_source: str


class _PaperHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.pdf_url: str | None = None
        self.title_parts: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value for key, value in attrs}
        if tag.lower() == "meta" and attributes.get("name", "").lower() == "citation_pdf_url":
            self.pdf_url = attributes.get("content")
        elif tag.lower() == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)

    @property
    def title(self) -> str:
        return " ".join("".join(self.title_parts).split())


def resolve_arxiv_pdf(url: str) -> str:
    match = re.match(r"^https?://(?:www\.)?arxiv\.org/abs/([^/?#]+)", url)
    if match:
        return f"https://arxiv.org/pdf/{match.group(1)}"
    return url


def _validate_pdf(data: bytes) -> None:
    if len(data) > MAX_PDF_BYTES:
        raise IngestionError("PDF 文件不能超过 100 MB")
    if not data.startswith(b"%PDF-"):
        raise IngestionError("下载或选择的文件不是有效的 PDF")


class IngestionService:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._owns_client = client is None
        self.client = client or httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(30.0, connect=15.0),
            headers={"user-agent": "PaperTrans/0.1"},
        )

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def ingest(self, source_kind: str, source_value: str | Path, destination: Path) -> IngestedPaper:
        if source_kind == "url":
            return self._ingest_url(str(source_value), destination)
        if source_kind in {"upload", "local_path"}:
            return self._ingest_file(Path(source_value), destination)
        raise IngestionError(f"不支持的论文来源: {source_kind}")

    def ingest_bytes(self, data: bytes, filename: str, destination: Path) -> IngestedPaper:
        _validate_pdf(data)
        destination.mkdir(parents=True, exist_ok=True)
        pdf_path = destination / "source.pdf"
        pdf_path.write_bytes(data)
        title = Path(filename).stem or "待解析论文"
        return IngestedPaper(title=title, pdf_path=pdf_path, canonical_source=filename)

    def _ingest_file(self, source: Path, destination: Path) -> IngestedPaper:
        if not source.is_file():
            raise IngestionError(f"论文文件不存在: {source}")
        data = source.read_bytes()
        _validate_pdf(data)
        destination.mkdir(parents=True, exist_ok=True)
        pdf_path = destination / "source.pdf"
        if source.resolve() != pdf_path.resolve():
            shutil.copyfile(source, pdf_path)
        return IngestedPaper(
            title=source.stem or "待解析论文",
            pdf_path=pdf_path,
            canonical_source=str(source),
        )

    def _ingest_url(self, source_url: str, destination: Path) -> IngestedPaper:
        parsed = urlparse(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise IngestionError("只支持 HTTP 或 HTTPS 论文链接")

        resolved_url = resolve_arxiv_pdf(source_url)
        data, content_type = self._download(resolved_url)
        title = Path(urlparse(resolved_url).path).stem

        if "html" in content_type.lower() or not data.startswith(b"%PDF-"):
            parser = _PaperHtmlParser()
            parser.feed(data.decode("utf-8", errors="ignore"))
            if not parser.pdf_url:
                raise IngestionError("该链接没有指向可下载的 PDF 论文")
            resolved_url = str(httpx.URL(resolved_url).join(parser.pdf_url))
            data, _content_type = self._download(resolved_url)
            title = parser.title or Path(urlparse(resolved_url).path).stem

        _validate_pdf(data)
        destination.mkdir(parents=True, exist_ok=True)
        pdf_path = destination / "source.pdf"
        pdf_path.write_bytes(data)
        return IngestedPaper(
            title=title or "待解析论文",
            pdf_path=pdf_path,
            canonical_source=resolved_url,
        )

    def _download(self, url: str) -> tuple[bytes, str]:
        try:
            with self.client.stream("GET", url) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > MAX_PDF_BYTES:
                    raise IngestionError("PDF 文件不能超过 100 MB")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_PDF_BYTES:
                        raise IngestionError("PDF 文件不能超过 100 MB")
                    chunks.append(chunk)
                return b"".join(chunks), content_type
        except IngestionError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise IngestionError(f"论文下载失败: {exc}") from exc
