from io import BytesIO
from zipfile import ZipFile

from app.models import Translation
from app.services.storage import create_translation_dir


def _completed_translation(client) -> tuple[str, object]:
    with client.app.state.session_factory() as session:
        translation = Translation(
            title="Artifact paper",
            source_kind="upload",
            source_value="paper.pdf",
            source_pdf_path="source.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status="completed",
            progress=100,
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    paper_dir = create_translation_dir(client.app.state.settings.data_dir, translation_id)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7\nartifact")
    (paper_dir / "translated.md").write_text("# 标题\n\n结果\n", encoding="utf-8")
    (paper_dir / "assets").mkdir()
    (paper_dir / "assets" / "figure.png").write_bytes(b"png")
    return translation_id, paper_dir


def test_serves_completed_artifacts(client):
    translation_id, _paper_dir = _completed_translation(client)

    pdf = client.get(f"/api/translations/{translation_id}/source.pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["content-disposition"].startswith("inline")

    markdown = client.get(f"/api/translations/{translation_id}/translated.md")
    assert markdown.status_code == 200
    assert markdown.text.startswith("#")

    asset = client.get(f"/api/translations/{translation_id}/assets/figure.png")
    assert asset.status_code == 200
    assert asset.content == b"png"

    assert client.get(f"/api/translations/{translation_id}/assets/missing.png").status_code == 404


def test_rejects_artifact_access_before_completion(client):
    created = client.post(
        "/api/translations",
        json={
            "source_kind": "url",
            "source_value": "https://example.com/paper.pdf",
            "target_language_code": "vi",
        },
    ).json()

    assert client.get(f"/api/translations/{created['id']}/source.pdf").status_code == 409
    assert client.get("/api/translations/missing/translated.md").status_code == 404


def test_rejects_asset_traversal(client):
    translation_id, _paper_dir = _completed_translation(client)
    response = client.get(
        f"/api/translations/{translation_id}/assets/%2E%2E%2Fsource.pdf"
    )
    assert response.status_code in {400, 404}


def test_exports_markdown_and_assets(client):
    translation_id, _paper_dir = _completed_translation(client)

    response = client.get(f"/api/translations/{translation_id}/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        assert "translated.md" in archive.namelist()
        assert "assets/figure.png" in archive.namelist()
