from collections.abc import Callable
from threading import Event, Thread
from time import sleep
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import Translation, utc_now

ACTIVE_STATUSES = {
    "downloading",
    "rendering",
    "layout",
    "ocr",
    "translating",
    "assembling",
}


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
    ) -> None:
        self.session_factory = session_factory
        self.pipeline = pipeline
        self.stop_event = stop_event or Event()

    def _claim(self) -> str | None:
        with self.session_factory() as session:
            translation = session.scalars(
                select(Translation)
                .where(Translation.status == "queued")
                .order_by(Translation.created_at, Translation.id)
                .limit(1)
            ).first()
            if translation is None:
                return None
            translation.attempts += 1
            translation.status = "downloading" if translation.source_kind == "url" else "rendering"
            translation.progress = 5
            translation.error_message = None
            session.commit()
            return translation.id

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
