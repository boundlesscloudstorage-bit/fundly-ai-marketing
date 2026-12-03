import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from fastapi.testclient import TestClient

from app.main import create_app
from app.services import link_tracking as lt
from app.db_models import DraftRecord
from tests.test_publisher import PublisherBase


class TagLinksTests(unittest.TestCase):
    def test_adds_utm_to_fundly_links_only(self):
        out = lt.tag_links("Join https://fundly.uk/start and see https://example.com/x", "Saving Goals!", "AB12")
        self.assertIn("https://fundly.uk/start?utm_source=x&utm_medium=social&utm_campaign=saving_goals&utm_content=ab12", out)
        self.assertIn("https://example.com/x", out)
        self.assertNotIn("example.com/x?", out)

    def test_keeps_trailing_punctuation_and_existing_query(self):
        out = lt.tag_links("Try https://www.fundly.uk/a?ref=1.", "t", "c")
        self.assertIn("https://www.fundly.uk/a?ref=1&utm_source=x", out)
        self.assertTrue(out.endswith("."))

    def test_never_overwrites_existing_utm(self):
        out = lt.tag_links("https://fundly.uk/?utm_source=newsletter", "t", "c")
        self.assertEqual(out.count("utm_source"), 1)
        self.assertIn("utm_source=newsletter", out)

    def test_lookalike_domains_not_tagged(self):
        text = "https://notfundly.uk/x https://fundly.uk.evil.com/x"
        self.assertEqual(lt.tag_links(text, "t", "c"), text)

    def test_no_links_unchanged_and_extra_domain_env(self):
        self.assertEqual(lt.tag_links("plain text", "t", "c"), "plain text")
        with mock.patch.dict(os.environ, {"FUNDLY_TRACKED_DOMAINS": "my.app"}):
            self.assertIn("utm_source", lt.tag_links("https://my.app/x", "t", "c"))
            self.assertNotIn("utm_source", lt.tag_links("https://fundly.uk/x", "t", "c"))


class PublishTaggingTests(PublisherBase):
    CAPTION = "Start at https://fundly.uk/start today"

    def posted_text(self):
        self.add_entry(caption=self.CAPTION, hashtags=())
        return self.run_due().items[0].text

    def test_setting_defaults_off_and_toggles(self):
        with self.session_factory() as session:
            self.assertFalse(lt.is_enabled(session))
        with self.session_factory() as session:
            lt.set_enabled(session, True)
        with self.session_factory() as session:
            self.assertTrue(lt.is_enabled(session))
        with self.session_factory() as session:
            lt.set_enabled(session, False)
        with self.session_factory() as session:
            self.assertFalse(lt.is_enabled(session))

    def test_off_means_text_is_untouched(self):
        self.assertEqual(self.posted_text(), self.CAPTION)

    def test_on_tags_the_published_text_but_not_the_saved_draft(self):
        with self.session_factory() as session:
            lt.set_enabled(session, True)
        text = self.posted_text()
        self.assertIn("utm_source=x", text)
        self.assertIn("utm_content=draft_calendar_t1", text)
        with self.session_factory() as session:
            self.assertEqual(session.get(DraftRecord, "draft-calendar-t1").caption, self.CAPTION)

    def test_tags_do_not_push_a_post_over_the_length_limit(self):
        caption = "https://fundly.uk/start " + "a" * 250
        with self.session_factory() as session:
            lt.set_enabled(session, True)
        self.add_entry(caption=caption, hashtags=())
        item = self.run_due().items[0]
        self.assertEqual(item.status, "dry_run")
        self.assertGreater(len(item.text), 280)


class EndpointTests(PublisherBase):
    def test_endpoint_round_trip(self):
        client = TestClient(create_app(self.session_factory))
        body = client.get("/api/link-tracking").json()
        self.assertFalse(body["enabled"])
        self.assertIn("utm_source=x", body["example_after"])
        self.assertTrue(client.post("/api/link-tracking", json={"enabled": True}).json()["enabled"])
        self.assertTrue(client.get("/api/link-tracking").json()["enabled"])
        self.assertFalse(client.post("/api/link-tracking", json={"enabled": False}).json()["enabled"])
        self.assertEqual(client.post("/api/link-tracking", json={"enabled": "maybe"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
