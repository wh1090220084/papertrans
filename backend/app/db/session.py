from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker


def create_engine_for_url(database_url: str) -> Engine:
    engine = create_engine(database_url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def migrate_schema(engine: Engine) -> None:
    """Add columns that were introduced after a database was first created.

    ``create_all`` only creates missing tables; it never alters an existing one, so
    every column added to an already-shipped table needs an entry here. Tests start
    from an empty database and cannot catch this, which is why the same oversight
    surfaced twice.
    """
    additions: dict[str, dict[str, str]] = {
        "translations": {
            "attempts": "INTEGER NOT NULL DEFAULT 0",
            "auto_overview": "BOOLEAN NOT NULL DEFAULT 0",
        },
        "overview_sections": {
            "target_chars": "INTEGER NOT NULL DEFAULT 0",
        },
    }
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table, columns in additions.items():
        if table not in existing_tables:
            continue
        present = {column["name"] for column in inspector.get_columns(table)}
        missing = {name: ddl for name, ddl in columns.items() if name not in present}
        if not missing:
            continue
        with engine.begin() as connection:
            for name, ddl in missing.items():
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session
