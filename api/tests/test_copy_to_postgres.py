import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select

from app.db_models import AppSettingRecord, DraftImageRecord, DraftRecord
from scripts.copy_to_postgres import CopyError, copy_database


def migrated_engine(path: Path):
    url = f"sqlite:///{path}"
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    return create_engine(url)


class CopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = migrated_engine(Path(self.tmp.name) / "source.db")
        self.target = migrated_engine(Path(self.tmp.name) / "target.db")
        when = datetime(2026, 12, 3, 12, 0)
        with self.source.begin() as connection:
            connection.execute(DraftRecord.__table__.insert(), [dict(
                id="d1", brand_id="fundly", topic="t", caption="c", hashtags=["#a"], platform="x", objective="education",
                tone="friendly", character_count=1, status="approved", created_at=when, updated_at=when,
                is_demo_generated=False, version=1)])
            connection.execute(AppSettingRecord.__table__.insert(), [dict(key="live_scheduled_armed", value="1")])

    def test_copies_rows_and_checks_counts(self):
        counts = copy_database(self.source, self.target, out=lambda _m: None)
        self.assertEqual(counts["drafts"], 1)
        self.assertEqual(counts["app_settings"], 1)
        with self.target.connect() as connection:
            row = connection.execute(select(DraftRecord.__table__)).mappings().one()
            self.assertEqual(row["hashtags"], ["#a"])
            self.assertEqual(row["created_at"].replace(tzinfo=None), datetime(2026, 12, 3, 12, 0))

    def test_refuses_a_target_that_already_has_rows(self):
        copy_database(self.source, self.target, out=lambda _m: None)
        with self.assertRaises(CopyError):
            copy_database(self.source, self.target, out=lambda _m: None)

    def test_refuses_a_target_without_tables(self):
        empty = create_engine(f"sqlite:///{Path(self.tmp.name) / 'empty.db'}")
        with self.assertRaises(CopyError) as ctx:
            copy_database(self.source, empty, out=lambda _m: None)
        self.assertIn("alembic upgrade head", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
