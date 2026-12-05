from contextlib import asynccontextmanager
from threading import Event

from fastapi import FastAPI

from app.services.worker import recover_active_jobs


@asynccontextmanager
async def app_lifespan(app: FastAPI):
    recover_active_jobs(app.state.session_factory)
    overview_service = getattr(app.state, "overview_service", None)
    if overview_service is not None:
        overview_service.recover()
    worker = app.state.worker
    if worker is None:
        yield
        return

    stop_event = Event()
    worker.stop_event = stop_event
    thread = worker.start()
    app.state.worker_thread = thread
    try:
        yield
    finally:
        stop_event.set()
        thread.join(timeout=5)
