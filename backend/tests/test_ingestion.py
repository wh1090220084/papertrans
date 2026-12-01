from pathlib import Path

import httpx
import pytest

from app.pipeline.ingestion import IngestionError, IngestionService, resolve_arxiv_pdf


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_ingests_direct_pdf_url(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("https://example.com/paper.pdf")
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.7\nfixture")

    result = IngestionService(client=_client(handler)).ingest(
        "url",
        "https://example.com/paper.pdf",
        tmp_path,
    )

    assert result.pdf_path == tmp_path / "source.pdf"
    assert result.pdf_path.read_bytes().startswith(b"%PDF-")
    assert result.title == "paper"


def test_resolves_html_landing_page_to_citation_pdf(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/article":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text='<meta name="citation_pdf_url" content="https://papers.example.com/file.pdf">',
            )
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.7\nreal")

    result = IngestionService(client=_client(handler)).ingest(
        "url",
        "https://papers.example.com/article",
        tmp_path,
    )

    assert result.canonical_source == "https://papers.example.com/file.pdf"


def test_rewrites_arxiv_abstract_url():
    assert resolve_arxiv_pdf("https://arxiv.org/abs/2611.27673").endswith("/pdf/2611.27673")


def test_rejects_html_without_pdf_link(tmp_path: Path):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<html>No paper</html>")

    with pytest.raises(IngestionError):
        IngestionService(client=_client(handler)).ingest(
            "url",
            "https://example.com/paper",
            tmp_path,
        )


def test_rejects_oversized_download(tmp_path: Path):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/pdf", "content-length": str(101 * 1024 * 1024)},
            content=b"%PDF-1.7\n",
        )

    with pytest.raises(IngestionError):
        IngestionService(client=_client(handler)).ingest(
            "url",
            "https://example.com/large.pdf",
            tmp_path,
        )


def test_copies_upload_and_validates_local_paths(tmp_path: Path):
    upload = tmp_path / "upload.pdf"
    upload.write_bytes(b"%PDF-1.7\nupload")
    destination = tmp_path / "managed"
    destination.mkdir()

    result = IngestionService().ingest("upload", upload, destination)
    assert result.pdf_path.read_bytes().startswith(b"%PDF-")

    missing_destination = tmp_path / "missing"
    missing_destination.mkdir()
    with pytest.raises(IngestionError):
        IngestionService().ingest("local_path", tmp_path / "missing.pdf", missing_destination)

    invalid = tmp_path / "invalid.pdf"
    invalid.write_text("not a pdf")
    invalid_destination = tmp_path / "invalid"
    invalid_destination.mkdir()
    with pytest.raises(IngestionError):
        IngestionService().ingest("local_path", invalid, invalid_destination)
