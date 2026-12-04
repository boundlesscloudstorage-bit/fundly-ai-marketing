import os
import unittest
from datetime import timedelta
from unittest import mock

from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_live_posting import LiveBase
from tests.test_publisher import NOW, PublisherBase


class ScheduleDryRunTests(PublisherBase):
    def schedule(self):
        with self.session_factory() as session:
            return self.service.schedule(session, now=NOW)

    def test_lists_due_and_upcoming_oldest_first(self) -> None:
        self.add_entry(entry_id="calendar-late", when=NOW + timedelta(hours=5))
        self.add_entry(entry_id="calendar-due", when=NOW - timedelta(minutes=5))
        result = self.schedule()
        self.assertTrue(result.will_run)
        self.assertEqual(len(result.due_times), 2)
        self.assertLess(result.due_times[0], result.due_times[1])

    def test_ignores_unapproved_other_channel_and_draftless_entries(self) -> None:
        self.add_entry(entry_id="calendar-draft", status="draft")
        self.add_entry(entry_id="calendar-ig", platform="instagram", channel="Instagram")
        self.add_entry(entry_id="calendar-none", with_draft=False)
        result = self.schedule()
        self.assertFalse(result.will_run)
        self.assertEqual(result.due_times, [])

    def test_finished_posts_drop_off_the_list(self) -> None:
        self.add_entry(entry_id="calendar-a")
        self.assertEqual(len(self.schedule().due_times), 1)
        self.run_due()
        self.assertEqual(self.schedule().due_times, [])

    def test_paused_returns_nothing(self) -> None:
        self.add_entry()
        with self.session_factory() as session:
            self.service.set_paused(session, True)
        self.assertEqual(self.schedule().due_times, [])
        self.assertFalse(self.schedule().will_run)

    def test_endpoint_is_served(self) -> None:
        self.add_entry(when=NOW - timedelta(minutes=5))
        client = TestClient(create_app(self.session_factory, publish_service=self.service))
        response = client.get("/api/publishing/schedule")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"will_run", "due_times"})


class ScheduleLiveTests(LiveBase):
    def test_live_but_not_armed_returns_nothing(self) -> None:
        self.add_entry(when=self.due)
        with self.session_factory() as session:
            result = self.service.schedule(session)
        self.assertFalse(result.will_run)
        self.assertEqual(result.due_times, [])

    def test_live_and_armed_lists_posts(self) -> None:
        self.add_entry(entry_id="calendar-first", when=self.due)
        self.post_now("calendar-first")
        self.arm()
        self.add_entry(entry_id="calendar-next", when=self.due + timedelta(hours=1))
        with self.session_factory() as session:
            result = self.service.schedule(session)
        self.assertTrue(result.will_run)
        self.assertEqual(len(result.due_times), 1)


if __name__ == "__main__":
    unittest.main()
