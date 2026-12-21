from sqlite3 import Connection

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

from .base import Base

__all__ = ["Base", "SessionLocal", "engine", "reset_db_engine"]


def _configure_sqlite(connection: Connection, _: object) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    connection.create_function(
        "lower", 1, lambda s: s.casefold() if s else s, deterministic=True
    )
    # В Python 3.12 sqlite3 иначе открывает транзакцию только на DML.
    connection.autocommit = False


def _create_engine() -> Engine:
    settings = get_settings()
    url = settings.get_database_url()
    if settings.DB_TYPE == "sqlite":
        db_engine = create_engine(
            url,
            echo=settings.DB_ECHO,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool if settings.DB_NAME == ":memory:" else None,
        )
        event.listen(db_engine, "connect", _configure_sqlite)
        return db_engine
    return create_engine(
        url,
        echo=settings.DB_ECHO,
        pool_pre_ping=True,
        isolation_level="REPEATABLE READ",
    )


engine = _create_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def reset_db_engine() -> Engine:
    global engine
    engine.dispose()
    engine = _create_engine()
    SessionLocal.configure(bind=engine)
    return engine
