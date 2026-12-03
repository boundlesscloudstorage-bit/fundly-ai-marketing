import base64
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db_models import DraftImageRecord, PublishLogRecord
from app.main import create_app
from tests.test_publisher import NOW, PublisherBase

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode()


class DraftDeleteTests(PublisherBase):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(create_app(self.session_factory))
        self.addCleanup(self.client.close)

    def make_draft(self, caption="A plain draft.") -> str:
        return self.client.post("/api/drafts", json={
            "topic": "habits", "caption": caption, "hashtags": ["#Fundly"], "platform": "x",
            "objective": "education", "tone": "friendly", "is_demo_generated": False,
        }).json()["id"]

    def ids(self) -> list[str]:
        return [d["id"] for d in self.client.get("/api/drafts").json()["items"]]

    def test_delete_removes_draft_and_its_poster(self) -> None:
        draft = self.make_draft()
        self.client.post(f"/api/drafts/{draft}/image", json={"data_base64": PNG, "alt_text": "a"})
        self.assertEqual(self.client.delete(f"/api/drafts/{draft}").status_code, 204)
        self.assertNotIn(draft, self.ids())
        with self.session_factory() as session:
            self.assertEqual(session.scalars(select(DraftImageRecord)).all(), [])

    def test_unknown_draft_is_404(self) -> None:
        self.assertEqual(self.client.delete("/api/drafts/nope").status_code, 404)

    def test_other_drafts_are_untouched(self) -> None:
        keep, drop = self.make_draft("Keep me."), self.make_draft("Drop me.")
        self.client.delete(f"/api/drafts/{drop}")
        self.assertEqual(self.ids(), [keep])

    def test_scheduled_draft_is_refused_until_unscheduled(self) -> None:
        entry = self.add_entry(entry_id="calendar-s", when=datetime.now(timezone.utc) + timedelta(days=1))
        draft = f"draft-{entry}"
        refused = self.client.delete(f"/api/drafts/{draft}")
        self.assertEqual(refused.status_code, 409)
        self.assertIn("Unschedule", refused.json()["detail"])
        self.assertIn(draft, self.ids())
        self.assertEqual(self.client.delete(f"/api/calendar/{entry}").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/drafts/{draft}").status_code, 204)

    def test_posted_draft_is_kept_as_history_even_after_unscheduling(self) -> None:
        entry = self.add_entry(entry_id="calendar-p", when=datetime.now(timezone.utc) - timedelta(minutes=1))
        draft = f"draft-{entry}"
        with self.session_factory() as session, session.begin():
            session.add(PublishLogRecord(
                id="log-1", calendar_entry_id=entry, draft_id=draft, brand_id="fundly", platform="x", mode="live",
                status="published", text="t", external_id="1", created_at=NOW,
            ))
        self.client.delete(f"/api/calendar/{entry}")
        refused = self.client.delete(f"/api/drafts/{draft}")
        self.assertEqual(refused.status_code, 409)
        self.assertIn("kept as a record", refused.json()["detail"])
        self.assertIn(draft, self.ids())


if __name__ == "__main__":
    unittest.main()
