import pytest

from app.models import Translation
from app.services.csdn_publish import PublishError, publish

MARKDOWN = """# 一篇测试论文的标题

摘要段落，用来确认发布前的摘取逻辑能拿到一段像样的文字而不是标题本身。
其中公式 $q_i^{ins}$ 与 $H_{q} = 128$ 必须原样保留。

$$
q_{ij}^* = concat[ q_i^{ins}, f_i^{ins} ]. \\tag{10}
$$
"""


class FakeClient:
    """Stands in for the network: records what would have been sent."""

    def __init__(self, status: int = 2):
        self.payload: dict | None = None
        self.saved_id = "1001"
        self._status = status

    def save_article(self, payload):
        from app.services.csdn_client import SaveResult

        self.payload = payload
        return SaveResult(article_id=self.saved_id, url="", created=not payload.get("id"))

    def get_article(self, article_id):
        return {"status": self._status, "title": self.payload["title"]}

    def upload_image(self, data, suffix, kind="body"):
        return "https://cdn.example.com/uploaded.png"

    def article_url(self, username, article_id):
        return f"https://blog.csdn.net/{username}/article/details/{article_id}"

    def close(self):
        pass


@pytest.fixture
def paper(client, settings) -> str:
    """A completed translation with its Markdown already on disk."""
    directory = settings.data_dir / "papers" / "tid-1"
    directory.mkdir(parents=True)
    (directory / "translated.md").write_text(MARKDOWN, encoding="utf-8")
    with client.app.state.session_factory() as session:
        session.add(
            Translation(
                id="tid-1",
                title="一篇测试论文的标题",
                source_kind="url",
                source_value="https://arxiv.org/abs/2601.00001",
                target_language_code="zh",
                target_language_name_zh="中文",
                target_language_name_en="Chinese",
                status="completed",
            )
        )
        session.commit()
    return "tid-1"


def _publish(client, settings, translation_id: str, fake: FakeClient, **kwargs):
    with client.app.state.session_factory() as session:
        translation = session.get(Translation, translation_id)
        outcome = publish(session, settings, translation, client=fake, **kwargs)
        session.commit()
        return outcome


def test_draft_keeps_status_two_and_records_the_article(client, settings, paper):
    fake = FakeClient()
    outcome = _publish(
        client, settings, paper, fake, cookie="c", username="tester", tags=["论文翻译"]
    )
    assert fake.payload["status"] == 2
    assert fake.payload["pubStatus"] == "draft"
    assert outcome.record.article_id == "1001"
    assert outcome.record.state == "draft"
    assert outcome.record.url.endswith("/1001")
    assert "机器翻译" in fake.payload["markdowncontent"]
    assert "https://arxiv.org/abs/2601.00001" in fake.payload["markdowncontent"]


def test_republishing_updates_the_previous_article(client, settings, paper):
    first = _publish(client, settings, paper, FakeClient(), cookie="c", tags=["t"])
    second_client = FakeClient()
    _publish(client, settings, paper, second_client, cookie="c", tags=["t"])
    assert second_client.payload["id"] == first.record.article_id
    assert second_client.payload["is_new"] == 0


def test_publishing_requires_tags(client, settings, paper):
    with pytest.raises(PublishError) as error:
        _publish(client, settings, paper, FakeClient(), cookie="c", mode="publish", tags=[])
    assert "标签" in str(error.value)


def test_missing_overview_is_explained(client, settings, paper):
    with pytest.raises(PublishError) as error:
        _publish(
            client, settings, paper, FakeClient(), cookie="c", content_kind="overview"
        )
    assert "导读" in str(error.value)


def test_reviewing_state_is_recorded_not_treated_as_failure(client, settings, paper):
    outcome = _publish(client, settings, paper, FakeClient(status=16), cookie="c", tags=["t"])
    assert outcome.record.state == "reviewing"


def test_config_roundtrip_and_cookie_hint(client):
    assert client.get("/api/publish/csdn").json()["configured"] is False

    response = client.put(
        "/api/publish/csdn",
        json={"cookie": "UserToken=abc; UserName=tester", "tags": ["论文翻译", "多模态"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert body["tags"] == ["论文翻译", "多模态"]
    assert "abc" not in body["cookie_hint"]
    assert "字符" in body["cookie_hint"]

    cleared = client.put("/api/publish/csdn", json={"clear_cookie": True}).json()
    assert cleared["configured"] is False


def test_publishing_without_a_cookie_is_a_400(client, paper):
    response = client.post(
        f"/api/translations/{paper}/publish/csdn",
        json={"content": "translated", "mode": "draft"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "csdn_not_configured"


def test_unknown_translation_is_a_404(client):
    client.put("/api/publish/csdn", json={"cookie": "UserToken=abc"})
    response = client.post(
        "/api/translations/nope/publish/csdn",
        json={"content": "translated", "mode": "draft"},
    )
    assert response.status_code == 404


def test_publish_records_are_listed(client, settings, paper):
    _publish(client, settings, paper, FakeClient(), cookie="c", tags=["t"])
    records = client.get(f"/api/translations/{paper}/publish").json()
    assert len(records) == 1
    assert records[0]["article_id"] == "1001"
    assert records[0]["state"] == "draft"
    # The fixture's project root has no KaTeX bridge, so a warning about that is
    # expected; what must not appear is an image warning for a paper without one.
    assert not any("图片" in warning for warning in records[0]["warnings"])


def test_publish_through_the_api_uses_the_stored_cookie(client, settings, paper, monkeypatch):
    client.put("/api/publish/csdn", json={"cookie": "UserToken=abc", "tags": ["论文翻译"]})

    from app.services import csdn_publish

    monkeypatch.setattr(csdn_publish, "CsdnClient", lambda cookie: FakeClient())
    response = client.post(
        f"/api/translations/{paper}/publish/csdn",
        json={"content": "translated", "mode": "draft"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["article_id"] == "1001"
    assert body["state"] == "draft"


def test_footer_only_appears_once_on_republish(client, settings, paper):
    _publish(client, settings, paper, FakeClient(), cookie="c", tags=["t"])
    second = FakeClient()
    _publish(client, settings, paper, second, cookie="c", tags=["t"])
    assert second.payload["markdowncontent"].count("本文由") == 1


def test_images_are_transferred_before_the_article_is_sent(client, settings, paper):
    directory = settings.data_dir / "papers" / paper
    (directory / "assets").mkdir(exist_ok=True)
    (directory / "assets" / "a.png").write_bytes(b"\x89PNG")
    (directory / "translated.md").write_text(
        MARKDOWN + "\n![Figure](assets/a.png)\n", encoding="utf-8"
    )

    fake = FakeClient()
    outcome = _publish(client, settings, paper, fake, cookie="c", tags=["t"])

    assert "https://cdn.example.com/uploaded.png" in fake.payload["markdowncontent"]
    assert "assets/a.png" not in fake.payload["markdowncontent"]
    assert any("图床" in warning for warning in outcome.warnings)


def test_missing_image_file_is_reported_not_swallowed(client, settings, paper):
    directory = settings.data_dir / "papers" / paper
    (directory / "translated.md").write_text(
        MARKDOWN + "\n![Figure](assets/gone.png)\n", encoding="utf-8"
    )

    fake = FakeClient()
    outcome = _publish(client, settings, paper, fake, cookie="c", tags=["t"])

    assert any("失败" in warning for warning in outcome.warnings)
    assert "assets/gone.png" in fake.payload["markdowncontent"]
