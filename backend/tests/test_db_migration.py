import sqlite3
from pathlib import Path

from app.core.config import Settings
from app.main import create_app


def test_create_app_adds_attempts_column_to_existing_database(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "papertrans.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE translations (
                id VARCHAR(36) PRIMARY KEY,
                status VARCHAR(30),
                progress INTEGER
            )
            """
        )

    create_app(Settings.from_root(tmp_path), start_background_worker=False)

    with sqlite3.connect(database_path) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(translations)").fetchall()
        }
    assert "attempts" in columns
    assert "auto_overview" in columns


def test_adds_columns_introduced_after_the_overview_tables_shipped(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "papertrans.db"
    with sqlite3.connect(database_path) as connection:
        # The shape of overview_sections before target_chars was added. Reading this
        # table raised "no such column" on a database created by an earlier version.
        connection.execute(
            """
            CREATE TABLE overview_sections (
                id VARCHAR(36) PRIMARY KEY,
                overview_id VARCHAR(36),
                order_index INTEGER,
                heading VARCHAR(500),
                role VARCHAR(30),
                page_start INTEGER,
                page_end INTEGER,
                source_hash VARCHAR(64),
                content_md TEXT,
                quote TEXT,
                status VARCHAR(20),
                error_message TEXT,
                updated_at DATETIME
            )
            """
        )

    create_app(Settings.from_root(tmp_path), start_background_worker=False)

    with sqlite3.connect(database_path) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(overview_sections)").fetchall()
        }
    assert "target_chars" in columns


def test_migration_is_idempotent(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    first = create_app(Settings.from_root(tmp_path), start_background_worker=False)
    first.state.engine.dispose()
    create_app(Settings.from_root(tmp_path), start_background_worker=False)
