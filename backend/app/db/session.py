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
    inspector = inspect(engine)
    if "translations" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("translations")}
    with engine.begin() as connection:
        if "attempts" not in columns:
            connection.execute(
                text("ALTER TABLE translations ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
            )
        if "auto_overview" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE translations ADD COLUMN auto_overview BOOLEAN NOT NULL DEFAULT 0"
                )
            )


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session
