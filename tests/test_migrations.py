from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from alembic import command
from app.core.config import Settings
from app.infrastructure.db.models import Base


def test_upgrade_and_downgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        TESTING=True, DB_TYPE="sqlite", DB_NAME=str(tmp_path / "alembic_test.db")
    )
    # env.py берёт URL напрямую из get_settings().
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_engine(settings.get_database_url())
    version = text("SELECT version_num FROM alembic_version")
    try:
        command.upgrade(config, "head")
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) == {
            "users",
            "suppliers",
            "buyers",
            "documents",
            "ocr_cache",
            "alembic_version",
        }
        with engine.connect() as connection:
            assert (
                connection.scalar(version)
                == ScriptDirectory.from_config(config).get_current_head()
            )

        for table in Base.metadata.tables.values():
            actual = {
                (idx["name"], tuple(idx["column_names"]), bool(idx["unique"]))
                for idx in inspector.get_indexes(table.name)
            }
            expected = {
                (idx.name, tuple(idx.columns.keys()), idx.unique)
                for idx in table.indexes
            }
            assert actual == expected, table.name

        command.downgrade(config, "base")
        # После отката Alembic оставляет только свою таблицу версий.
        assert inspect(engine).get_table_names() == ["alembic_version"]
        with engine.connect() as connection:
            assert connection.scalar(version) is None
            assert not connection.execute(
                text(
                    "SELECT name FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"
                )
            ).all()
    finally:
        engine.dispose()
