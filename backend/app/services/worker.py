import logging
from collections.abc import Callable
from threading import Event, Thread
from time import sleep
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


class TranslationWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        pipeline: RunnablePipeline,
        stop_event: Event | None = None,
        on_completed: Callable[[str], None] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.pipeline = pipeline
        self.stop_event = stop_event or Event()
        self.on_completed = on_completed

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
        with self.session_factory() as session:
            translation = session.get(Translation, translation_id)
            if translation is None:
                raise RuntimeError(f"Translation disappeared while processing: {translation_id}")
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
                if retry_available:
                    retry_available = False
                    self._prepare_retry(translation_id)
                    continue
                self._fail(translation_id, exc)
                return True

    def run_forever(self) -> None:
        while not self.stop_event.is_set():
            processed = self.process_once()
            if not processed:
                self.stop_event.wait(0.75)

    def start(self) -> Thread:
        thread = Thread(target=self.run_forever, name="paper-translation-worker", daemon=True)
        thread.start()
        return thread
