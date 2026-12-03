from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models import Translation, TranslationBlock


def _create_url_translation(client, code: str = "vi"):
    return client.post(
        "/api/translations",
        json={
            "source_kind": "url",
            "source_value": "https://example.com/paper.pdf",
            "target_language_code": code,
        },
    )


def test_create_list_and_get_translation(client):
    response = _create_url_translation(client)
    assert response.status_code == 202
    created = response.json()
    assert created["status"] == "queued"
    assert created["progress"] == 0
    assert created["target_language_name_zh"] == "越南语"

    listed = client.get("/api/translations")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == created["id"]

    detail = client.get(f"/api/translations/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["source_value"] == "https://example.com/paper.pdf"


def test_translation_rejects_unknown_language_and_invalid_source(client):
    assert _create_url_translation(client, "unknown").status_code == 422
    invalid = client.post(
        "/api/translations",
        json={
            "source_kind": "url",
            "source_value": "file:///local/paper.pdf",
            "target_language_code": "vi",
        },
    )
    assert invalid.status_code == 422


def test_translation_moves_between_nodes(client):
    translation_id = _create_url_translation(client).json()["id"]
    node_id = client.post("/api/nodes", json={"name": "多模态"}).json()["id"]

    moved = client.patch(f"/api/translations/{translation_id}", json={"node_id": node_id})
    assert moved.status_code == 200
    assert moved.json()["node_id"] == node_id

    cleared = client.patch(f"/api/translations/{translation_id}", json={"node_id": None})
    assert cleared.status_code == 200
    assert cleared.json()["node_id"] is None

    unknown = client.patch(f"/api/translations/{translation_id}", json={"node_id": "missing"})
    assert unknown.status_code == 422


def test_retry_failed_translation_requeues_it(client):
    created = _create_url_translation(client).json()
    with client.app.state.session_factory() as session:
        stored = session.get(Translation, created["id"])
        stored.status = "failed"
        stored.error_message = "OCR failed"
        session.commit()

    retried = client.post(f"/api/translations/{created['id']}/retry")
    assert retried.status_code == 202
    assert retried.json()["status"] == "queued"
    assert retried.json()["error_message"] is None


@pytest.mark.parametrize("terminal_status", ["completed", "failed"])
def test_delete_finished_translation_removes_record_and_files(
    client,
    terminal_status: str,
):
    created = _create_url_translation(client).json()
    paper_dir = client.app.state.settings.data_dir / "papers" / created["id"]
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    (paper_dir / "translated.md").write_text("# 完成", encoding="utf-8")
    with client.app.state.session_factory() as session:
        stored = session.get(Translation, created["id"])
        stored.status = terminal_status
        session.commit()

    response = client.delete(f"/api/translations/{created['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert not paper_dir.exists()
    assert client.get(f"/api/translations/{created['id']}").status_code == 404
    with client.app.state.session_factory() as session:
        assert session.get(Translation, created["id"]) is None


def test_cancel_queued_translation_removes_record_and_files(client):
    created = _create_url_translation(client).json()
    paper_dir = client.app.state.settings.data_dir / "papers" / created["id"]
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")
    with client.app.state.session_factory() as session:
        session.add(
            TranslationBlock(
                translation_id=created["id"],
                page_number=1,
                reading_order=1,
                kind="paragraph",
                source_text="Queued paper",
            )
        )
        session.commit()

    response = client.delete(f"/api/translations/{created['id']}")

    assert response.status_code == 204
    assert not paper_dir.exists()
    assert client.get(f"/api/translations/{created['id']}").status_code == 404
    with client.app.state.session_factory() as session:
        # The row is deleted with a Core DELETE, so blocks go via the FK cascade.
        assert session.get(Translation, created["id"]) is None
        assert session.scalar(
            select(TranslationBlock).where(
                TranslationBlock.translation_id == created["id"]
            )
        ) is None


def test_files_are_removed_only_after_the_record_is_gone(client, monkeypatch):
    created = _create_url_translation(client).json()
    paper_dir = client.app.state.settings.data_dir / "papers" / created["id"]
    paper_dir.mkdir(parents=True)
    (paper_dir / "source.pdf").write_bytes(b"%PDF-1.7")

    import shutil as shutil_module

    real_rmtree = shutil_module.rmtree
    record_still_there: list[bool] = []

    def spy(path, **kwargs):
        with client.app.state.session_factory() as session:
            record_still_there.append(session.get(Translation, created["id"]) is not None)
        real_rmtree(path, **kwargs)

    monkeypatch.setattr("app.api.translations.shutil.rmtree", spy)

    assert client.delete(f"/api/translations/{created['id']}").status_code == 204
    assert record_still_there == [False]
    assert not paper_dir.exists()


def test_delete_active_translation_is_rejected(client):
    created = _create_url_translation(client).json()
    paper_dir = client.app.state.settings.data_dir / "papers" / created["id"]
    paper_dir.mkdir(parents=True)
    source = paper_dir / "source.pdf"
    source.write_bytes(b"%PDF-1.7")
    with client.app.state.session_factory() as session:
        session.get(Translation, created["id"]).status = "ocr"
        session.commit()

    response = client.delete(f"/api/translations/{created['id']}")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "translation_not_deletable"
    assert "不能删除" in response.json()["detail"]["message"]
    assert source.is_file()
    assert client.get(f"/api/translations/{created['id']}").status_code == 200


def test_delete_unknown_translation_returns_not_found(client):
    response = client.delete("/api/translations/missing")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "translation_not_found"


def test_upload_creates_managed_source_pdf(client):
    response = client.post(
        "/api/translations",
        data={"target_language_code": "en"},
        files={"file": ("paper.pdf", b"%PDF-1.7\nfixture", "application/pdf")},
    )
    assert response.status_code == 202
    created = response.json()
    assert created["source_kind"] == "upload"
    assert created["source_value"] == "paper.pdf"

    paper_dir = client.app.state.settings.data_dir / "papers" / created["id"]
    assert (paper_dir / "source.pdf").read_bytes().startswith(b"%PDF-")


def _age(client, translation_id: str, hour: int) -> None:
    with client.app.state.session_factory() as session:
        stored = session.get(Translation, translation_id)
        stored.created_at = datetime(2026, 1, 1, hour, tzinfo=timezone.utc)
        session.commit()


def test_queue_positions_follow_arrival_order(client):
    later = _create_url_translation(client).json()
    sooner = _create_url_translation(client).json()
    # created_at alone must decide, not insertion order.
    _age(client, later["id"], 2)
    _age(client, sooner["id"], 1)

    listed = {
        item["id"]: item["queue_position"]
        for item in client.get("/api/translations").json()
    }
    assert listed == {sooner["id"]: 1, later["id"]: 2}
    assert client.get(f"/api/translations/{sooner['id']}").json()["queue_position"] == 1


def test_queue_endpoint_reports_the_running_job_and_waiting_list(client):
    running = _create_url_translation(client).json()
    waiting = _create_url_translation(client).json()
    _age(client, running["id"], 1)
    _age(client, waiting["id"], 2)
    with client.app.state.session_factory() as session:
        session.get(Translation, running["id"]).status = "ocr"
        session.commit()

    queue = client.get("/api/translations/queue").json()

    assert queue["active"]["id"] == running["id"]
    assert queue["active"]["queue_position"] is None
    assert [item["id"] for item in queue["waiting"]] == [waiting["id"]]
    assert queue["waiting"][0]["queue_position"] == 1


def test_finished_translation_has_no_queue_position(client):
    created = _create_url_translation(client).json()
    assert created["queue_position"] == 1

    with client.app.state.session_factory() as session:
        session.get(Translation, created["id"]).status = "completed"
        session.commit()

    assert client.get(f"/api/translations/{created['id']}").json()["queue_position"] is None
