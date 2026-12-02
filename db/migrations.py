from sqlalchemy import inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.schema import CreateColumn

from .database import Base
from .models import Invoice


def _has_document_type(connection: Connection) -> bool:
    return any(
        column["name"] == "document_type"
        for column in inspect(connection).get_columns(Invoice.__tablename__)
    )


def prepare_database(engine: Engine) -> None:
    with engine.begin() as connection:
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(bind=connection)
        if _has_document_type(connection):
            return

        column = CreateColumn(Invoice.__table__.c.document_type).compile(
            dialect=connection.dialect
        )
        try:
            connection.exec_driver_sql(f"ALTER TABLE invoices ADD COLUMN {column}")
        except DBAPIError:
            # Другой процесс мог добавить колонку между проверкой и ALTER TABLE.
            if not _has_document_type(connection):
                raise
