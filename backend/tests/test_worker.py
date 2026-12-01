from app.models import Translation
from app.services.worker import TranslationWorker, recover_active_jobs


def _add_translation(session_factory, status: str = "queued") -> str:
    with session_factory() as session:
        translation = Translation(
            title="Worker paper",
            source_kind="url",
            source_value="https://example.com/paper.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            status=status,
        )
        session.add(translation)
        session.commit()
        return translation.id


def test_worker_completes_queued_job_and_reports_stages(client):
    session_factory = client.app.state.session_factory
    translation_id = _add_translation(session_factory)
    observed: list[tuple[str, int]] = []

    class FakePipeline:
        call_count = 0

        def run(self, claimed_id, on_stage):
            self.call_count += 1
            assert claimed_id == translation_id
            on_stage("layout", 30)
            with session_factory() as session:
                observed.append((session.get(Translation, claimed_id).status, 30))
            on_stage("translating", 70)

    pipeline = FakePipeline()
    worker = TranslationWorker(session_factory, pipeline)

    assert worker.process_once() is True
    assert pipeline.call_count == 1
    assert observed == [("layout", 30)]
    with session_factory() as session:
        stored = session.get(Translation, translation_id)
        assert stored.status == "completed"
        assert stored.progress == 100
        assert stored.completed_at is not None

    assert worker.process_once() is False


def test_worker_retries_once_then_marks_failure(client):
    session_factory = client.app.state.session_factory
    translation_id = _add_translation(session_factory)

    class FailingPipeline:
        call_count = 0

        def run(self, _claimed_id, _on_stage):
            self.call_count += 1
            raise RuntimeError("model exploded")

    pipeline = FailingPipeline()
    worker = TranslationWorker(session_factory, pipeline)

    assert worker.process_once() is True
    assert pipeline.call_count == 2
    with session_factory() as session:
        stored = session.get(Translation, translation_id)
        assert stored.status == "failed"
        assert "model exploded" in stored.error_message


def test_worker_recovers_active_jobs_after_restart(client):
    session_factory = client.app.state.session_factory
    translation_id = _add_translation(session_factory, status="translating")

    recover_active_jobs(session_factory)

    with session_factory() as session:
        stored = session.get(Translation, translation_id)
        assert stored.status == "queued"
        assert stored.progress == 0
