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
