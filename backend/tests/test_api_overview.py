import re
import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.overview_config import OverviewSettings
from app.main import create_app
from app.models import Translation
from app.pipeline.overview_model import FakeTextModel, OverviewModelError

PARAGRAPH = "This paragraph explains the mechanism and why the step is necessary. " * 12

PAPER = "\n".join(
    [
        "# Test Paper",
        "",
        "Jane Doe, John Roe",
        "",
        "## Abstract",
        "",
        "We study the mismatch problem between an agent's model and its harness. " * 4,
        "",
        "## 1 Introduction",
        "",
        PARAGRAPH,
        "",
        "## 2 Related Work",
        "",
        PARAGRAPH,
        "",
        "## 3 Method",
        "",
        PARAGRAPH,
        "",
        "## 3.1 Step One",
        "",
        PARAGRAPH,
        "",
        "## 4 Experiments",
        "",
        PARAGRAPH,
        "",
        "## 5 Conclusion",
        "",
        PARAGRAPH,
        "",
        "## References",
        "",
        "[1] Someone. A cited paper. 2024. " * 20,
    ]
)


def _responder(*, system: str, user: str, max_tokens: int) -> str:
    if "<原文>" in user:
        text = user.split("<原文>", 1)[1].split("</原文>", 1)[0]
        target_match = re.search(r"约 (\d+) 个汉字", user)
        target = int(target_match.group(1)) if target_match else 300
        body = "本节导读说明关键做法与结果，并解释为什么这一步是必要的。" * (target // 24 + 6)
        quote = next(
            (
                part.strip()
                for part in text.split(". ")
                if len(part.strip()) > 45 and "$" not in part
            ),
            text.strip()[:60],
        )
        return f'{body}\n\n> 原文引用: "{quote}"'
    if "请写“总述”" in user:
        return (
            "这篇论文要解决智能体模型与脚手架之间的错配问题。"
            "已有做法只继承最新一代，因此会错过可复用的历史组件。"
            "关键一步是把双向历史继承做成循环内的显式决策。"
            "结果显示紧凑模型也能在垂类任务上接近大模型。"
            "这意味着脚手架与模型应当被一起优化。"
        )
    return "【30 秒】\n它解决错配问题，靠历史继承。\n\n【3 分钟】\n问题、前人不足、关键一步、结果与局限。"


def _boom(**kwargs) -> str:
    raise OverviewModelError("密钥无效", retryable=False)


def _quote_repair_responder(*, system: str, user: str, max_tokens: int) -> str:
    """Never anchors a quote on the first pass; only the repair call succeeds."""
    if "逐字摘录一句话" in user:
        text = user.split("<原文>", 1)[1].split("</原文>", 1)[0]
        quote = next(
            (
                part.strip()
                for part in text.split(". ")
                if len(part.strip()) > 45 and "$" not in part
            ),
            text.strip()[:60],
        )
        return f'> 原文引用: "{quote}"'
    result = _responder(system=system, user=user, max_tokens=max_tokens)
    if "<原文>" in user:
        # Drop the quote line, the way a length correction sometimes does.
        return result.split("\n\n> 原文引用")[0]
    return result


def _make_app(tmp_path, responder=_responder, enabled: bool = True):
    settings = Settings.from_root(tmp_path)
    app = create_app(
        settings,
        start_background_worker=False,
        overview_settings=OverviewSettings(backend="off"),
    )
    if enabled:
        app.state.overview_service._model_factory = lambda: FakeTextModel(responder)
    return app, settings


def _add_paper(
    app,
    settings: Settings,
    *,
    status: str = "completed",
    auto_overview: bool = False,
) -> str:
    with app.state.session_factory() as session:
        translation = Translation(
            title="Test Paper",
            source_kind="local_path",
            source_value="/tmp/test.pdf",
            target_language_code="zh",
            target_language_name_zh="中文",
            target_language_name_en="Chinese",
            status=status,
            progress=100 if status == "completed" else 40,
            auto_overview=auto_overview,
        )
        session.add(translation)
        session.commit()
        session.refresh(translation)
        translation_id = translation.id
    paper_dir = settings.data_dir / "papers" / translation_id
    paper_dir.mkdir(parents=True, exist_ok=True)
    (paper_dir / "source.md").write_text(PAPER, encoding="utf-8")
    return translation_id


def _wait(client: TestClient, translation_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/translations/{translation_id}/overview")
        if response.status_code == 200:
            payload = response.json()
            if payload["status"] in {"completed", "failed"}:
                return payload
        time.sleep(0.05)
    raise AssertionError("导读生成超时")


def test_generates_overview_end_to_end(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        response = client.post(f"/api/translations/{translation_id}/overview")
        assert response.status_code == 202
        plan = response.json()
        assert plan["call_count"] == len(plan["sections"]) + 2
        assert plan["body_chars"] > 0

        payload = _wait(client, translation_id)

    assert payload["status"] == "completed"
    assert payload["headline"]
    assert payload["narrative_md"].startswith("这篇论文要解决")
    assert payload["spoken_short"]
    assert all(section["content_md"] for section in payload["sections"])
    # References must never produce a guide section.
    assert all("References" not in section["heading"] for section in payload["sections"])

    paper_dir = settings.data_dir / "papers" / translation_id
    overview_md = (paper_dir / "overview.md").read_text(encoding="utf-8")
    assert "## 总述" in overview_md
    assert "## 汇报速用" in overview_md
    assert (paper_dir / "overview.json").is_file()


def test_overview_failure_does_not_touch_translation_status(tmp_path):
    app, settings = _make_app(tmp_path, responder=_boom)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        client.post(f"/api/translations/{translation_id}/overview")
        payload = _wait(client, translation_id)
        translation = client.get(f"/api/translations/{translation_id}").json()

    assert payload["status"] == "failed"
    assert "密钥无效" in payload["error_message"]
    assert translation["status"] == "completed"
    assert translation["error_message"] is None


def test_rejects_when_backend_is_not_configured(tmp_path):
    app, settings = _make_app(tmp_path, enabled=False)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        response = client.post(f"/api/translations/{translation_id}/overview")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "overview_disabled"


def test_rejects_incomplete_translation(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings, status="translating")

    with TestClient(app) as client:
        response = client.post(f"/api/translations/{translation_id}/overview")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "translation_not_completed"


def test_second_request_reuses_completed_overview(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        client.post(f"/api/translations/{translation_id}/overview")
        _wait(client, translation_id)
        again = client.post(f"/api/translations/{translation_id}/overview")

    assert again.status_code == 202
    assert again.json()["status"] == "completed"


def test_library_payload_carries_the_headline(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        client.post(f"/api/translations/{translation_id}/overview")
        payload = _wait(client, translation_id)
        listing = client.get("/api/translations").json()

    row = next(item for item in listing if item["id"] == translation_id)
    assert row["overview_status"] == "completed"
    assert row["overview_headline"] == payload["headline"]


def test_plan_reports_calls_without_creating_anything(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        plan = client.get(f"/api/translations/{translation_id}/overview/plan").json()
        assert plan["call_count"] == len(plan["sections"]) + 2
        assert plan["body_chars"] > 0
        assert all(section["target_chars"] > 0 for section in plan["sections"])
        # Planning must not touch the database or the model.
        assert client.get(f"/api/translations/{translation_id}/overview").status_code == 404


def test_missing_quote_is_repaired_without_regenerating_the_section(tmp_path):
    app, settings = _make_app(tmp_path, responder=_quote_repair_responder)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        client.post(f"/api/translations/{translation_id}/overview")
        payload = _wait(client, translation_id)

    assert payload["status"] == "completed"
    assert payload["sections"]
    assert all(section["quote"] for section in payload["sections"])
    assert all(section["status"] == "completed" for section in payload["sections"])


def test_auto_overview_runs_when_the_checkbox_was_on(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings, auto_overview=True)

    app.state.overview_service.auto_start(translation_id)

    with TestClient(app) as client:
        payload = _wait(client, translation_id)

    assert payload["status"] == "completed"
    assert payload["sections"]


def test_auto_overview_does_nothing_when_the_checkbox_was_off(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings, auto_overview=False)

    app.state.overview_service.auto_start(translation_id)

    with TestClient(app) as client:
        assert client.get(f"/api/translations/{translation_id}/overview").status_code == 404


def test_auto_overview_is_skipped_when_the_backend_is_unconfigured(tmp_path):
    app, settings = _make_app(tmp_path, enabled=False)
    translation_id = _add_paper(app, settings, auto_overview=True)

    # Must not raise: an unconfigured backend is a normal state, not a failure.
    app.state.overview_service.auto_start(translation_id)

    with TestClient(app) as client:
        assert client.get(f"/api/translations/{translation_id}/overview").status_code == 404


def test_create_translation_stores_the_overview_flag(tmp_path):
    app, settings = _make_app(tmp_path, enabled=False)

    with TestClient(app) as client:
        response = client.post(
            "/api/translations",
            json={
                "source_kind": "url",
                "source_value": "https://example.com/paper.pdf",
                "target_language_code": "zh",
                "generate_overview": True,
            },
        )

    assert response.status_code == 202
    with app.state.session_factory() as session:
        row = session.get(Translation, response.json()["id"])
        assert row.auto_overview is True


def test_a_rejected_key_stops_the_run_instead_of_failing_every_section(tmp_path):
    calls: list[str] = []

    def refused(*, system: str, user: str, max_tokens: int) -> str:
        calls.append(user[:40])
        raise OverviewModelError("接口密钥无效或没有权限", retryable=False)

    app, settings = _make_app(tmp_path, responder=refused)
    # One worker makes the saving deterministic: after the first refusal there is
    # nobody left to start another section.
    app.state.overview_service.max_workers = 1
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        client.post(f"/api/translations/{translation_id}/overview")
        payload = _wait(client, translation_id)

    assert payload["status"] == "failed"
    assert "接口不可用" in (payload["error_message"] or "")
    assert len(calls) == 1


def test_missing_overview_returns_404(tmp_path):
    app, settings = _make_app(tmp_path)
    translation_id = _add_paper(app, settings)

    with TestClient(app) as client:
        response = client.get(f"/api/translations/{translation_id}/overview")

    assert response.status_code == 404
