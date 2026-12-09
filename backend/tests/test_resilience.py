from time import monotonic

import pytest

from app.pipeline.ingestion import IngestionError
from app.pipeline.models import LocalModelError
from app.pipeline.runner import _looks_like_oom, _ordered
from app.pipeline.translator import TranslationError
from app.services.worker import TranslationWorker, _retryable


class _FakePipeline:
    def run(self, *_args, **_kwargs):
        raise AssertionError("not used")

    def release(self):
        pass


def test_errors_that_cannot_fix_themselves_are_not_retried():
    assert _retryable(IngestionError("404")) is False
    assert _retryable(LocalModelError("model missing")) is False


def test_transient_errors_are_still_retried():
    assert _retryable(TranslationError("empty output")) is True
    # Unknown failures keep the old behaviour: one retry, in case it was a hiccup.
    assert _retryable(RuntimeError("cuda blew up")) is True


def test_out_of_memory_is_recognised_through_the_wrapping_text():
    assert _looks_like_oom(RuntimeError("translation failed: CUDA out of memory. Tried to allocate"))
    assert _looks_like_oom(RuntimeError("torch.OutOfMemoryError: out of memory"))
    assert not _looks_like_oom(ValueError("bad placeholder"))


def test_progress_reports_never_go_backwards():
    seen: list[tuple[str, int]] = []
    emit = _ordered(lambda status, progress: seen.append((status, progress)))

    emit("ocr", 14)
    emit("ocr", 60)
    emit("ocr", 33)  # a late callback from a parallel recognition worker
    emit("translating", 60)

    assert [progress for _status, progress in seen] == [14, 60, 60]
    assert seen[-1][0] == "translating"


def test_worker_reports_a_stalled_job_only_while_one_is_active():
    worker = TranslationWorker(
        session_factory=None,  # never used: only the stall bookkeeping is under test
        pipeline=_FakePipeline(),
        stall_timeout_minutes=1,
    )

    assert worker.stalled_for() is None  # idle: nothing to warn about

    worker._active_id = "job-1"
    worker._last_activity = monotonic() - 30
    assert worker.stalled_for() is None  # 30 s into a 60 s limit

    worker._last_activity = monotonic() - 90
    assert worker.stalled_for() == pytest.approx(90, abs=5)


def test_stall_watchdog_can_be_disabled():
    worker = TranslationWorker(
        session_factory=None,
        pipeline=_FakePipeline(),
        stall_timeout_minutes=0,
    )
    worker._active_id = "job-1"
    worker._last_activity = monotonic() - 10_000

    assert worker.stalled_for() is None
