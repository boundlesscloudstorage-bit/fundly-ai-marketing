import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

from app.database import create_session_factory
from app.db_models import CalendarRecord, DraftRecord, PublishLogRecord
from app.main import create_app
from app.services.publisher import DryRunPoster, PostResult, PublishService, build_post_text

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


class LivePosterStub:
    mode = "live"

    def __init__(self) -> None:
        self.posted: list[str] = []

    def post(self, text: str) -> PostResult:
        self.posted.append(text)
        return PostResult(external_id=f"x-{len(self.posted)}")


class ExplodingPoster:
    mode = "dry_run"

    def post(self, text: str) -> PostResult:
        raise RuntimeError("token=SECRET-VALUE-123")


class PublisherBase(unittest.TestCase):
    def setUp(self) -> None:
        # Never inherit X_PUBLISH_MODE from a developer's real api/.env.
        env = mock.patch.dict(os.environ, {"X_PUBLISH_MODE": "dry_run"})
        env.start()
        self.addCleanup(env.stop)
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        config.attributes["database_url"] = "sqlite://"
        connection = self.engine.connect()
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        connection.close()
        self.session_factory = create_session_factory(self.engine)
        self.service = PublishService(DryRunPoster())

    def tearDown(self) -> None:
        self.engine.dispose()

    def add_entry(self, *, entry_id="calendar-t1", caption="Small steps add up.", hashtags=("#Fundly",), status="approved",
                  platform="x", channel="X", when=NOW - timedelta(minutes=5), with_draft=True) -> str:
        draft_id = f"draft-{entry_id}"
        with self.session_factory() as session, session.begin():
            if with_draft:
                session.add(DraftRecord(
                    id=draft_id, brand_id="fundly", topic="t", caption=caption, hashtags=list(hashtags), platform=platform,
                    objective="education", tone="friendly", character_count=len(caption), status=status,
                    created_at=NOW, updated_at=NOW, is_demo_generated=False, version=1,
                ))
            session.add(CalendarRecord(
                id=entry_id, draft_id=draft_id if with_draft else None, brand_id="fundly", channel=channel, title="t",
                body=caption, status="Scheduled", scheduled_for=when, is_demo=True,
            ))
        return entry_id

    def run_due(self, service=None, now=NOW):
        with self.session_factory() as session:
            return (service or self.service).run_due(session, now=now)

    def log_rows(self) -> list[PublishLogRecord]:
        with self.session_factory() as session:
            return list(session.scalars(select(PublishLogRecord).order_by(PublishLogRecord.created_at, PublishLogRecord.id)).all())


class PublishRulesTests(PublisherBase):
    def test_due_approved_x_entry_is_dry_run_and_never_repeated(self) -> None:
        self.add_entry()
        first = self.run_due()
        self.assertEqual([item.status for item in first.items], ["dry_run"])
        self.assertEqual(first.items[0].text, "Small steps add up.\n\n#Fundly")
        self.assertTrue(first.items[0].external_id.startswith("dry-run-"))
        self.assertEqual(self.run_due().processed, 0)
        self.assertEqual(len(self.log_rows()), 1)

    def test_future_non_x_and_draftless_entries_are_ignored(self) -> None:
        self.add_entry(entry_id="calendar-future", when=NOW + timedelta(hours=1))
        self.add_entry(entry_id="calendar-insta", platform="instagram", channel="Instagram")
        self.add_entry(entry_id="calendar-demo", with_draft=False)
        self.assertEqual(self.run_due().processed, 0)
        self.assertEqual(self.log_rows(), [])

    def test_unapproved_draft_is_blocked_then_posts_after_approval(self) -> None:
        self.add_entry(status="draft")
        blocked = self.run_due()
        self.assertEqual([item.status for item in blocked.items], ["blocked"])
        self.assertIn("not approved", blocked.items[0].reason)
        with self.session_factory() as session, session.begin():
            session.get(DraftRecord, "draft-calendar-t1").caption = "Edited after scheduling."
        self.assertEqual(self.run_due().processed, 0)
        with self.session_factory() as session, session.begin():
            session.get(DraftRecord, "draft-calendar-t1").caption = "Small steps add up."
        self.assertEqual(blocked.items[0].text, "Small steps add up.\n\n#Fundly")
        self.assertEqual(self.run_due().processed, 0, "identical blocked row must not repeat")
        with self.session_factory() as session, session.begin():
            session.get(DraftRecord, "draft-calendar-t1").status = "approved"
        self.assertEqual([item.status for item in self.run_due().items], ["dry_run"])

    def test_unsupported_claims_are_blocked_at_publish_time(self) -> None:
        self.add_entry(caption="Guaranteed returns every month!")
        result = self.run_due()
        self.assertEqual(result.items[0].status, "blocked")
        self.assertIn("unsupported investment claims", result.items[0].reason)

    def test_over_length_text_is_blocked(self) -> None:
        self.add_entry(caption="x" * 281, hashtags=())
        result = self.run_due()
        self.assertEqual(result.items[0].status, "blocked")
        self.assertIn("281", result.items[0].reason)

    def test_pause_stops_everything_and_resume_restores(self) -> None:
        self.add_entry()
        with self.session_factory() as session:
            self.service.set_paused(session, True)
        paused = self.run_due()
        self.assertTrue(paused.paused)
        self.assertEqual((paused.processed, self.log_rows()), (0, []))
        with self.session_factory() as session:
            self.service.set_paused(session, False)
        self.assertEqual(self.run_due().processed, 1)

    def test_provider_failure_is_logged_without_leaking_error_text(self) -> None:
        self.add_entry()
        result = self.run_due(PublishService(ExplodingPoster()))
        self.assertEqual(result.items[0].status, "failed")
        self.assertEqual(result.items[0].reason, "Posting failed (RuntimeError).")
        self.assertNotIn("SECRET", " ".join(str(vars(row)) for row in self.log_rows()))

    def test_dry_run_does_not_block_a_later_live_post_and_live_posts_once(self) -> None:
        self.add_entry()
        self.assertEqual(self.run_due().items[0].status, "dry_run")
        live = LivePosterStub()
        service = PublishService(live)
        self.assertEqual(self.run_due(service).items[0].status, "published")
        self.assertEqual(self.run_due(service).processed, 0)
        self.assertEqual(len(live.posted), 1)

    def test_database_refuses_a_second_published_row_for_one_entry(self) -> None:
        self.add_entry()
        self.run_due(PublishService(LivePosterStub()))
        with self.assertRaises(IntegrityError):
            with self.session_factory() as session, session.begin():
                session.add(PublishLogRecord(
                    id="dup", calendar_entry_id="calendar-t1", draft_id=None, brand_id="fundly", platform="x",
                    mode="live", status="published", text="again", created_at=NOW,
                ))

    def test_hashtags_are_added_only_while_they_fit(self) -> None:
        self.assertEqual(build_post_text("a" * 270, ["#One", "#Two"]), "a" * 270 + "\n\n#One")  # #Two would pass 280
        self.assertEqual(build_post_text("a" * 276, ["#One"]), "a" * 276)  # no tag fits; caption is never cut
        self.assertEqual(build_post_text("Hello", ["#One", "#Two"]), "Hello\n\n#One #Two")


class PublishApiTests(PublisherBase):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(create_app(self.session_factory, publish_service=self.service))

    def tearDown(self) -> None:
        self.client.close()
        super().tearDown()

    def test_status_pause_resume_run_and_log(self) -> None:
        self.add_entry(when=datetime.now(timezone.utc) - timedelta(minutes=1))
        status = self.client.get("/api/publishing/status").json()
        self.assertEqual((status["mode"], status["paused"], status["due_count"], status["live_available"]), ("dry_run", False, 1, False))
        self.assertTrue(self.client.post("/api/publishing/pause").json()["paused"])
        self.assertTrue(self.client.post("/api/publishing/run").json()["paused"])
        self.assertFalse(self.client.post("/api/publishing/resume").json()["paused"])
        run = self.client.post("/api/publishing/run").json()
        self.assertEqual((run["mode"], run["processed"], run["items"][0]["status"]), ("dry_run", 1, "dry_run"))
        log = self.client.get("/api/publishing/log").json()
        self.assertEqual((log["total"], log["items"][0]["status"]), (1, "dry_run"))

    def test_status_separates_ready_posts_from_ones_needing_attention(self) -> None:
        past = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.add_entry(entry_id="calendar-ok", when=past)
        self.add_entry(entry_id="calendar-draft", status="draft", when=past)
        status = self.client.get("/api/publishing/status").json()
        self.assertEqual((status["due_count"], status["attention_count"]), (1, 1))
        self.client.post("/api/publishing/run")
        status = self.client.get("/api/publishing/status").json()
        self.assertEqual((status["due_count"], status["attention_count"]), (0, 1))

    def test_live_mode_is_refused_and_posts_nothing(self) -> None:
        self.add_entry(when=datetime.now(timezone.utc) - timedelta(minutes=1))
        # A service without a live poster (nothing set up) must refuse live mode outright.
        client = TestClient(create_app(self.session_factory, publish_service=PublishService()))
        with mock.patch.dict(os.environ, {"X_PUBLISH_MODE": "live"}):
            self.assertEqual(client.post("/api/publishing/run").status_code, 503)
            self.assertIn("not set up", client.get("/api/publishing/status").json()["note"])
        client.close()
        self.assertEqual(self.log_rows(), [])


class CalendarTimezoneRegressionTests(PublisherBase):
    def test_scheduled_time_keeps_its_true_instant_across_offsets(self) -> None:
        client = TestClient(create_app(self.session_factory))
        draft = client.post("/api/drafts", json={
            "topic": "habits", "caption": "Small steps add up.", "hashtags": ["#Fundly"], "platform": "x",
            "objective": "education", "tone": "friendly", "is_demo_generated": False,
        }).json()
        client.patch(f"/api/drafts/{draft['id']}", json={"status": "approved"})
        local = timezone(timedelta(hours=-6))
        target = (datetime.now(local) + timedelta(days=2)).replace(microsecond=0)
        created = client.post("/api/calendar", json={"draft_id": draft["id"], "scheduled_for": target.isoformat()}).json()

        def stored_time() -> datetime:
            # Re-read from the database: the create/patch responses echo the in-memory value.
            entries = client.get("/api/calendar").json()["items"]
            return datetime.fromisoformat(next(e for e in entries if e["id"] == created["id"])["scheduled_for"])

        self.assertEqual(stored_time(), target)
        moved = target + timedelta(hours=3)
        client.patch(f"/api/calendar/{created['id']}", json={"scheduled_for": moved.isoformat()})
        self.assertEqual(stored_time(), moved)
        client.close()


if __name__ == "__main__":
    unittest.main()
