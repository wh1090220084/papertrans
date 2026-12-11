import os
from pathlib import Path

from fastapi import FastAPI

from app import __version__
from app.api.health import router as health_router
from app.api.languages import router as languages_router
from app.api.nodes import router as nodes_router
from app.api.publish import router as publish_router
from app.api.overview import router as overview_router
from app.api.translations import router as translations_router
from app.core.config import Settings
from app.core.lifespan import app_lifespan
from app.core.logging import setup_logging
from app.core.overview_config import OverviewSettings
from app.db.base import Base
from app.db.session import create_engine_for_url, create_session_factory, migrate_schema
from app.services.overview import OverviewService
from app import models  # noqa: F401

# transformers 5.x fetches compiled kernels from the Hub on the first forward pass
# and checks the publisher's trust over the network. Without a token that check
# fails, so every batch raised after a ~60 s wait. Must be set before the models
# are imported/used; the eager path is fast enough here.
os.environ.setdefault("USE_HUB_KERNELS", "NO")


def create_app(
    settings: Settings | None = None,
    *,
    start_background_worker: bool = True,
    overview_settings: OverviewSettings | None = None,
) -> FastAPI:
    resolved = settings or Settings.from_root(Path(__file__).parents[2])
    setup_logging(resolved.project_root / "logs")
    engine = create_engine_for_url(resolved.database_url)
    Base.metadata.create_all(bind=engine)
    migrate_schema(engine)
    app = FastAPI(title="Paper Translation", version=__version__, lifespan=app_lifespan)
    app.state.settings = resolved
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.worker = None
    app.state.worker_thread = None
    app.state.overview_service = OverviewService(
        session_factory=app.state.session_factory,
        data_dir=resolved.data_dir,
        project_root=resolved.project_root,
        settings=overview_settings or OverviewSettings.from_env(),
    )
    if start_background_worker:
        from app.pipeline.runner import PaperTranslationPipeline
        from app.services.worker import TranslationWorker

        pipeline = PaperTranslationPipeline(
            session_factory=app.state.session_factory,
            data_dir=resolved.data_dir,
            project_root=resolved.project_root,
        )
        app.state.worker = TranslationWorker(
            app.state.session_factory,
            pipeline,
            on_completed=app.state.overview_service.auto_start,
        )
    app.include_router(health_router, prefix="/api")
    app.include_router(languages_router, prefix="/api")
    app.include_router(nodes_router, prefix="/api")
    app.include_router(translations_router, prefix="/api")
    app.include_router(overview_router, prefix="/api")
    app.include_router(publish_router, prefix="/api")
    return app


app = create_app()
