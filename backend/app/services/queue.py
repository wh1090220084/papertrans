"""Single-flight queue for translation jobs.

The pipeline holds several GB of model weights on the GPU, so exactly one
translation may run at a time; everything else waits in creation order. The
order and the "only one active job" rule are enforced in SQL rather than in
Python so a second process (uvicorn reload, a second console) cannot slip a
job in beside a running one.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Translation

QUEUED = "queued"
ACTIVE_STATUSES = frozenset(
    {
        "downloading",
        "rendering",
        "layout",
        "ocr",
        "translating",
        "assembling",
    }
)
FINISHED_STATUSES = frozenset({"completed", "failed"})


def active_translation(session: Session) -> Translation | None:
    """Return the job occupying the pipeline, if there is one."""
    return session.scalars(
        select(Translation)
        .where(Translation.status.in_(ACTIVE_STATUSES))
        .order_by(Translation.updated_at, Translation.id)
        .limit(1)
    ).first()


def waiting_translations(session: Session) -> list[Translation]:
    """Queued jobs in the order the worker will pick them up."""
    return list(
        session.scalars(
            select(Translation)
            .where(Translation.status == QUEUED)
            .order_by(Translation.created_at, Translation.id)
        )
    )


def queue_positions(session: Session) -> dict[str, int]:
    """Map queued translation id -> 1-based place in line."""
    return {
        translation.id: position
        for position, translation in enumerate(waiting_translations(session), start=1)
    }


def queue_position(session: Session, translation_id: str) -> int | None:
    return queue_positions(session).get(translation_id)
