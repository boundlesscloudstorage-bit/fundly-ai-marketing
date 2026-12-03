import unittest
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import XSettings
from app.db_models import MentionRecord, PostMetricRecord, PublishLogRecord, XConnectionRecord
from app.main import create_app
from app.services.analytics import AnalyticsError, AnalyticsService
from app.services.x_connection import TokenCipher, XConnectionService, generate_token_key
from tests.test_publisher import NOW, PublisherBase


class FakeLookup:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.status = 200
        self.reject_post_fields = False
        self.data: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.reject_post_fields and "post.fields" in request.url.params:
            return httpx.Response(400, json={})
        if self.status != 200:
            return httpx.Response(self.status, json={})
        wanted = request.url.params["ids"].split(",")
        return httpx.Response(200, json={"data": [d for d in self.data if d["id"] in wanted]})

    def factory(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def metrics(post_id, impressions=100, likes=5, replies=1, reposts=2, quotes=0, bookmarks=3):
    return {"id": post_id, "public_metrics": {
        "impression_count": impressions, "like_count": likes, "reply_count": replies,
        "retweet_count": reposts, "quote_count": quotes, "bookmark_count": bookmarks}}


class AnalyticsBase(PublisherBase):
    def setUp(self) -> None:
        super().setUp()
        self.api = FakeLookup()
        self.clock = [NOW]
        settings = XSettings(client_id="cid", client_secret="s", token_key=generate_token_key())
        x = XConnectionService(settings, self.api.factory, clock=lambda: NOW)
        cipher = TokenCipher(settings.token_key)
        with self.session_factory() as session:
            session.add(XConnectionRecord(
                brand_id="fundly", x_user_id="100", x_username="fundlyai", access_token_enc=cipher.encrypt("tok"),
                refresh_token_enc=cipher.encrypt("r"), scope="tweet.read", expires_at=NOW + timedelta(days=30),
                needs_reconnect=False, connected_at=NOW, updated_at=NOW))
            session.commit()
        self.service = AnalyticsService(x, self.api.factory, clock=lambda: self.clock[0])

    def add_post(self, post_id, text="A post.", mode="live", status="published", minutes_ago=60):
        with self.session_factory() as session:
            session.add(PublishLogRecord(
                id=f"log-{post_id}-{mode}-{status}", calendar_entry_id=f"cal-{post_id}", draft_id=None, brand_id="fundly",
                platform="x", mode=mode, status=status, text=text, external_id=post_id,
                created_at=NOW - timedelta(minutes=minutes_ago)))
            session.commit()

    def refresh(self):
        with self.session_factory() as session:
            return self.service.refresh(session)

    def summary(self):
        with self.session_factory() as session:
            return self.service.summary(session)


class RefreshTests(AnalyticsBase):
    def test_no_live_posts_means_no_call_to_x(self) -> None:
        self.add_post("1", mode="dry_run", status="dry_run")
        result = self.refresh()
        self.assertEqual(result.updated, 0)
        self.assertIn("No live posts", result.message)
        self.assertEqual(self.api.calls, [])

    def test_only_live_published_posts_are_looked_up_and_stored(self) -> None:
        self.add_post("11")
        self.add_post("12", status="failed")
        self.add_post("13", mode="dry_run", status="dry_run")
        self.api.data = [metrics("11", impressions=200, likes=10)]
        result = self.refresh()
        self.assertEqual((result.updated, result.missing), (1, 0))
        self.assertEqual(self.api.calls[0].url.params["ids"], "11")
        self.assertIn("public_metrics", self.api.calls[0].url.params["post.fields"])
        with self.session_factory() as session:
            row = session.scalars(select(PostMetricRecord)).one()
            self.assertEqual((row.post_id, row.impressions, row.likes), ("11", 200, 10))

    def test_same_day_refresh_updates_the_same_row_and_a_new_day_adds_one(self) -> None:
        self.add_post("11")
        self.api.data = [metrics("11", impressions=100)]
        self.refresh()
        self.api.data = [metrics("11", impressions=150)]
        self.refresh()
        self.clock[0] = NOW + timedelta(days=1)
        self.api.data = [metrics("11", impressions=400)]
        self.refresh()
        with self.session_factory() as session:
            rows = session.scalars(select(PostMetricRecord).order_by(PostMetricRecord.captured_on)).all()
        self.assertEqual([r.impressions for r in rows], [150, 400])
        self.assertEqual(self.summary().items[0].impressions, 400)  # latest snapshot wins

    def test_deleted_posts_are_reported_not_fatal(self) -> None:
        self.add_post("11")
        self.add_post("12")
        self.api.data = [metrics("11")]
        result = self.refresh()
        self.assertEqual((result.updated, result.missing), (1, 1))
        self.assertIn("could not be found", result.message)

    def test_falls_back_to_tweet_fields(self) -> None:
        self.add_post("11")
        self.api.data = [metrics("11")]
        self.api.reject_post_fields = True
        self.assertEqual(self.refresh().updated, 1)
        self.assertIn("tweet.fields", self.api.calls[-1].url.params)

    def test_errors_are_plain_and_store_nothing(self) -> None:
        self.add_post("11")
        for status, fragment in ((402, "credits"), (429, "rate limit"), (401, "Reconnect")):
            self.api.status = status
            with self.assertRaises(AnalyticsError) as ctx:
                self.refresh()
            self.assertIn(fragment, str(ctx.exception))
        with self.session_factory() as session:
            self.assertEqual(session.scalars(select(PostMetricRecord)).all(), [])

    def test_not_connected(self) -> None:
        self.add_post("11")
        with self.session_factory() as session:
            session.delete(session.get(XConnectionRecord, "fundly"))
            session.commit()
        with self.assertRaises(AnalyticsError):
            self.refresh()


class SummaryTests(AnalyticsBase):
    def test_empty_summary(self) -> None:
        summary = self.summary()
        self.assertEqual((summary.totals.posts, summary.items, summary.top_post_id, summary.last_refreshed), (0, [], None, None))

    def test_posts_without_numbers_yet_are_listed_honestly(self) -> None:
        self.add_post("11")
        item = self.summary().items[0]
        self.assertFalse(item.has_numbers)
        self.assertIsNone(item.engagement_rate)

    def test_totals_rates_and_top_post(self) -> None:
        self.add_post("11", minutes_ago=120)
        self.add_post("12", minutes_ago=60)
        self.add_post("13", minutes_ago=30)
        self.api.data = [
            metrics("11", impressions=100, likes=4, replies=1, reposts=0, quotes=0),   # 5 engagements
            metrics("12", impressions=300, likes=20, replies=2, reposts=3, quotes=1),  # 26
            metrics("13", impressions=0, likes=0, replies=0, reposts=0, quotes=0),     # none
        ]
        self.refresh()
        summary = self.summary()
        self.assertEqual([i.post_id for i in summary.items], ["13", "12", "11"])  # newest first
        self.assertEqual((summary.totals.posts, summary.totals.impressions, summary.totals.engagements), (3, 400, 31))
        self.assertEqual(summary.totals.engagement_rate, round(31 / 400, 4))
        self.assertEqual(summary.top_post_id, "12")
        by_id = {i.post_id: i for i in summary.items}
        self.assertEqual(by_id["12"].engagement_rate, round(26 / 300, 4))
        self.assertIsNone(by_id["13"].engagement_rate)  # no impressions, no division
        self.assertIsNotNone(summary.last_refreshed)

    def test_reply_counts_come_from_the_mentions_inbox(self) -> None:
        with self.session_factory() as session:
            for pid, status in (("m1", "replied"), ("m2", "new"), ("m3", "skipped")):
                session.add(MentionRecord(id=pid, brand_id="fundly", author_id="2", author_username="a", author_name="",
                                          text="t", posted_at=NOW, fetched_at=NOW, status=status, updated_at=NOW))
            session.commit()
        totals = self.summary().totals
        self.assertEqual((totals.mentions_received, totals.replies_sent), (3, 1))


class AnalyticsApiTests(AnalyticsBase):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(create_app(self.session_factory, analytics_service=self.service))
        self.addCleanup(self.client.close)

    def test_summary_never_calls_x_and_refresh_does(self) -> None:
        self.add_post("11")
        self.api.data = [metrics("11")]
        self.assertEqual(self.client.get("/api/analytics/summary").status_code, 200)
        self.assertEqual(self.api.calls, [])
        refreshed = self.client.post("/api/analytics/refresh")
        self.assertEqual((refreshed.status_code, refreshed.json()["updated"]), (200, 1))
        self.assertEqual(self.client.get("/api/analytics/summary").json()["items"][0]["impressions"], 100)

    def test_refresh_errors_surface_plainly(self) -> None:
        self.add_post("11")
        self.api.status = 402
        response = self.client.post("/api/analytics/refresh")
        self.assertEqual(response.status_code, 502)
        self.assertIn("credits", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
