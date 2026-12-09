import logging
import os
from collections.abc import Callable
from threading import Event, Thread
from time import monotonic, sleep
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import Translation, utc_now
from app.services.queue import ACTIVE_STATUSES, QUEUED, active_translation

logger = logging.getLogger(__name__)


class RunnablePipeline(Protocol):
    def run(self, translation_id: str, on_stage: Callable[[str, int], None]) -> None: ...


def recover_active_jobs(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        session.execute(
            update(Translation)
            .where(Translation.status.in_(ACTIVE_STATUSES))
            .values(status="queued", progress=0, error_message=None, updated_at=utc_now())
        )
        session.commit()


def _retryable(exc: BaseException) -> bool:
    """Whether running the paper again could plausibly succeed.

    Unknown exceptions default to retryable so a transient CUDA or network hiccup
    still gets its second chance; the errors that cannot fix themselves opt out by
    setting ``retryable = False``.
    """
    return bool(getattr(exc, "retryable", True))


def _stall_timeout_from_env() -> float:
    """Minutes without progress before the worker gives up on a wedged call."""
    raw = os.environ.get("PAPERTRANS_STALL_TIMEOUT_MINUTES", "20")
    try:
        return float(raw)
    except ValueError:
        return 20.0


class TranslationWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        pipeline: RunnablePipeline,
        stop_event: Event | None = None,
        on_completed: Callable[[str], None] | None = None,
        stall_timeout_minutes: float | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.pipeline = pipeline
        self.stop_event = stop_event or Event()
        self.on_completed = on_completed
        if stall_timeout_minutes is None:
            stall_timeout_minutes = _stall_timeout_from_env()
        self.stall_timeout = max(0.0, stall_timeout_minutes) * 60
        self._active_id: str | None = None
        self._last_activity = monotonic()

    def _touch(self) -> None:
        self._last_activity = monotonic()

    def stalled_for(self) -> float | None:
        """Seconds without progress on the active job, or None when healthy."""
        if self.stall_timeout <= 0 or self._active_id is None:
            return None
        idle = monotonic() - self._last_activity
        return idle if idle >= self.stall_timeout else None

    def _watch_stall(self) -> None:
        """Exit the process when a model call has wedged.

        A hung CUDA kernel cannot be interrupted from Python, and every thread
        waiting on it stays wedged too. Killing the process is the only recovery;
        the caches on disk mean the restart resumes instead of repeating work.
        """
        if self.stall_timeout <= 0:
            return
        while not self.stop_event.wait(30):
            idle = self.stalled_for()
            if idle is None:
                continue
            logger.critical(
                "no progress for %.0f min on %s — the model call is wedged and cannot be "
                "interrupted; exiting so the supervisor restarts with the cached work",
                idle / 60,
                self._active_id,
            )
            os._exit(1)

    def _claim(self) -> str | None:
        with self.session_factory() as session:
            if active_translation(session) is not None:
                # Another job already owns the pipeline; keep waiting instead of
                # starting a second one on the same GPU.
                return None
            candidate = session.scalars(
                select(Translation)
                .where(Translation.status == QUEUED)
                .order_by(Translation.created_at, Translation.id)
                .limit(1)
            ).first()
            if candidate is None:
                return None
            status = "downloading" if candidate.source_kind == "url" else "rendering"
            # Claiming and the single-flight check share one statement: the
            # EXISTS subquery sees no active job only while no other writer has
            # committed one, so two workers cannot both win different rows.
            busy = (
                select(Translation.id)
                .where(Translation.status.in_(ACTIVE_STATUSES))
                .exists()
            )
            claimed = session.execute(
                update(Translation)
                .where(
                    Translation.id == candidate.id,
                    Translation.status == QUEUED,
                    ~busy,
                )
                .values(
                    status=status,
                    progress=5,
                    attempts=Translation.attempts + 1,
                    error_message=None,
                    updated_at=utc_now(),
                )
            ).rowcount
            session.commit()
            if claimed != 1:
                return None
            return candidate.id

    def _set_stage(self, translation_id: str, status: str, progress: int) -> None:
        if status not in ACTIVE_STATUSES:
            raise ValueError(f"Unknown pipeline stage: {status}")
        self._touch()
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            if translation is None:
                raise RuntimeError(f"Translation disappeared while processing: {translation_id}")
            # OCR progress is reported from parallel recognition workers, so a
            # late callback can arrive after the next stage already reported a
            # higher value. Ignoring it keeps the bar from jumping backwards and
            # from flipping the visible stage back to "ocr".
            if progress < (translation.progress or 0):
                return
            translation.status = status
            translation.progress = max(0, min(99, progress))
            translation.error_message = None
            session.commit()

    def _complete(self, translation_id: str) -> None:
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            translation.status = "completed"
            translation.progress = 100
            translation.error_message = None
            translation.completed_at = utc_now()
            session.commit()
        # A follow-up job (the reading guide) must never be able to fail a
        # translation that already finished.
        if self.on_completed is not None:
            try:
                self.on_completed(translation_id)
            except Exception:  # noqa: BLE001
                logger.exception("post-completion hook failed for %s", translation_id)

    def _fail(self, translation_id: str, error: Exception) -> None:
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            translation.status = "failed"
            translation.error_message = str(error)[:4000]
            session.commit()

    def _prepare_retry(self, translation_id: str) -> None:
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            translation.attempts += 1
            translation.status = "downloading" if translation.source_kind == "url" else "rendering"
            translation.progress = 5
            translation.error_message = None
            session.commit()

    def process_once(self) -> bool:
        translation_id = self._claim()
        if translation_id is None:
            return False

        retry_available = True
        self._active_id = translation_id
        self._touch()
        try:
            while True:
                try:
                    self.pipeline.run(
                        translation_id,
                        lambda status, progress: self._set_stage(
                            translation_id,
                            status,
                            progress,
                        ),
                    )
                    self._complete(translation_id)
                    return True
                except Exception as exc:
                    if retry_available and _retryable(exc):
                        retry_available = False
                        logger.warning(
                            "translation %s failed, retrying once: %s",
                            translation_id,
                            exc,
                        )
                        self._prepare_retry(translation_id)
                        continue
                    if not _retryable(exc):
                        logger.error(
                            "translation %s failed permanently: %s",
                            translation_id,
                            exc,
                        )
                    self._fail(translation_id, exc)
                    return True
        finally:
            # Release once per task, after the retry has been used or not needed.
            # Releasing per attempt made every retry reload the 7B weights.
            self._active_id = None
            release = getattr(self.pipeline, "release", None)
            if callable(release):
                release()

    def run_forever(self) -> None:
        while not self.stop_event.is_set():
            processed = self.process_once()
            if not processed:
                self.stop_event.wait(0.75)

    def start(self) -> Thread:
        thread = Thread(target=self.run_forever, name="paper-translation-worker", daemon=True)
        thread.start()
        if self.stall_timeout > 0:
            Thread(
                target=self._watch_stall,
                name="paper-translation-watchdog",
                daemon=True,
            ).start()
        return thread
