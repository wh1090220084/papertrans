from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings.from_root(tmp_path)


@pytest.fixture
def client(settings: Settings) -> TestClient:
    with TestClient(create_app(settings, start_background_worker=False)) as test_client:
        yield test_client
