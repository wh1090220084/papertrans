from datetime import datetime, timedelta, timezone

from app.models import Translation
from app.services.worker import TranslationWorker, recover_active_jobs


def _add_translation(
    session_factory,
    status: str = "queued",
    created_at: datetime | None = None,
) -> str:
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
        if created_at is not None:
            translation.created_at = created_at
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


def test_worker_leaves_the_next_job_queued_while_one_is_running(client):
    session_factory = client.app.state.session_factory
    running_id = _add_translation(session_factory, status="translating")
    waiting_id = _add_translation(session_factory)

    class ForbiddenPipeline:
        def run(self, _claimed_id, _on_stage):
            raise AssertionError("the worker must not start a second job")

    worker = TranslationWorker(session_factory, ForbiddenPipeline())

    assert worker.process_once() is False
    with session_factory() as session:
        waiting = session.get(Translation, waiting_id)
        assert waiting.status == "queued"
        assert waiting.attempts == 0
        assert session.get(Translation, running_id).status == "translating"


def test_worker_claims_queued_jobs_oldest_first(client):
    session_factory = client.app.state.session_factory
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Inserted newest first so only created_at can decide the order.
    second_id = _add_translation(session_factory, created_at=start + timedelta(minutes=1))
    first_id = _add_translation(session_factory, created_at=start)
    order: list[str] = []

    class RecordingPipeline:
        def run(self, claimed_id, _on_stage):
            order.append(claimed_id)

    worker = TranslationWorker(session_factory, RecordingPipeline())

    assert worker.process_once() is True
    assert worker.process_once() is True
    assert order == [first_id, second_id]
    assert worker.process_once() is False


def test_claim_skips_a_job_taken_by_another_worker(client):
    session_factory = client.app.state.session_factory
    translation_id = _add_translation(session_factory)

    class ForbiddenPipeline:
        def run(self, _claimed_id, _on_stage):
            raise AssertionError("a claimed job must not run twice")

    worker = TranslationWorker(session_factory, ForbiddenPipeline())
    assert worker._claim() == translation_id
    # A second worker sees the job is already active and stays idle.
    assert TranslationWorker(session_factory, ForbiddenPipeline())._claim() is None
