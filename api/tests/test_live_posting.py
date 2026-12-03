import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.publisher import LiveNotArmed, PublishBlocked, PublishService
from app.services.x_connection import XConnectionError
from app.services.x_poster import XPoster
from tests.test_publisher import PublisherBase

TOKEN = "live-access-token-VALUE"


class FakeTweets:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.status = 201
        self.body = {"data": {"id": "1900000000000000001", "text": "x"}}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return httpx.Response(self.status, json=self.body if self.status in (200, 201) else {"title": "nope"})

    def factory(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler))


class LiveBase(PublisherBase):
    def setUp(self) -> None:
        super().setUp()
        self.tweets = FakeTweets()
        self.token = lambda: TOKEN
        self.service = PublishService(live_poster_factory=lambda: XPoster(self.token, self.tweets.factory))
        patcher = mock.patch.dict(os.environ, {"X_PUBLISH_MODE": "live"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.due = datetime.now(timezone.utc) - timedelta(minutes=1)

    def post_now(self, entry_id):
        with self.session_factory() as session:
            return self.service.post_now(session, entry_id)

    def arm(self):
        with self.session_factory() as session:
            return self.service.set_armed(session, True)


class XPosterTests(unittest.TestCase):
    def poster(self, tweets, token=lambda: TOKEN):
        return XPoster(token, tweets.factory)

    def test_success_returns_post_id_and_sends_bearer_text_only(self) -> None:
        tweets = FakeTweets()
        result = self.poster(tweets).post("Hello X")
        self.assertEqual(result.external_id, "1900000000000000001")
        request = tweets.calls[0]
        self.assertEqual(request.url.path, "/2/tweets")
        self.assertEqual(request.headers["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(request.content, b'{"text":"Hello X"}')

    def test_rejections_become_plain_reasons_without_secrets(self) -> None:
        from app.services.publisher import PostRejected

        for status, fragment in ((402, "credits"), (403, "refused"), (429, "rate limit"), (401, "Reconnect"), (500, "HTTP 500")):
            tweets = FakeTweets()
            tweets.status = status
            with self.assertRaises(PostRejected) as ctx:
                self.poster(tweets).post("hi")
            self.assertIn(fragment, ctx.exception.reason)
            self.assertNotIn(TOKEN, ctx.exception.reason)

    def test_network_error_says_to_check_x_before_retrying(self) -> None:
        from app.services.publisher import PostRejected

        def boom(request):
            raise httpx.ConnectTimeout("t")

        poster = XPoster(lambda: TOKEN, lambda: httpx.Client(transport=httpx.MockTransport(boom)))
        with self.assertRaises(PostRejected) as ctx:
            poster.post("hi")
        self.assertIn("Check x.com", ctx.exception.reason)

    def test_missing_connection_is_a_safe_failure(self) -> None:
        from app.services.publisher import PostRejected

        def no_token():
            raise XConnectionError("X is not connected. Connect X first.", status_code=409)

        with self.assertRaises(PostRejected) as ctx:
            self.poster(FakeTweets(), no_token).post("hi")
        self.assertIn("not connected", ctx.exception.reason)


class LiveGateTests(LiveBase):
    def test_scheduled_run_is_refused_until_armed_and_posts_nothing(self) -> None:
        self.add_entry(when=self.due)
        with self.session_factory() as session, self.assertRaises(LiveNotArmed):
            self.service.run_due(session)
        self.assertEqual(self.tweets.calls, [])
        self.assertEqual(self.log_rows(), [])

    def test_arming_is_refused_before_a_first_manual_live_post(self) -> None:
        with self.assertRaises(PublishBlocked) as ctx:
            self.arm()
        self.assertIn("by hand", str(ctx.exception))

    def test_arming_is_refused_when_not_in_live_mode(self) -> None:
        with mock.patch.dict(os.environ, {"X_PUBLISH_MODE": "dry_run"}), self.assertRaises(PublishBlocked):
            self.arm()

    def test_manual_post_then_arm_then_scheduled_posts(self) -> None:
        first = self.add_entry(entry_id="calendar-a", when=self.due)
        item = self.post_now(first)
        self.assertEqual((item.status, item.mode, item.external_id), ("published", "live", "1900000000000000001"))
        self.assertTrue(self.arm().live_armed)
        self.add_entry(entry_id="calendar-b", caption="Second post.", when=self.due)
        with self.session_factory() as session:
            run = self.service.run_due(session)
        self.assertEqual([i.calendar_entry_id for i in run.items], ["calendar-b"])  # a is not posted twice
        self.assertEqual(len(self.tweets.calls), 2)

    def test_manual_post_cannot_repeat_an_entry(self) -> None:
        entry = self.add_entry(when=self.due)
        self.post_now(entry)
        with self.assertRaises(PublishBlocked):
            self.post_now(entry)
        self.assertEqual(len(self.tweets.calls), 1)

    def test_manual_post_still_applies_content_rules_and_pause(self) -> None:
        draft = self.add_entry(entry_id="calendar-d", status="draft", when=self.due)
        with self.assertRaises(PublishBlocked):
            self.post_now(draft)
        ok = self.add_entry(entry_id="calendar-ok", when=self.due)
        with self.session_factory() as session:
            self.service.set_paused(session, True)
        with self.assertRaises(PublishBlocked):
            self.post_now(ok)
        self.assertEqual(self.tweets.calls, [])

    def test_failed_live_post_is_logged_plainly_and_not_retried_automatically(self) -> None:
        entry = self.add_entry(when=self.due)
        self.tweets.status = 402
        item = self.post_now(entry)
        self.assertEqual(item.status, "failed")
        self.assertIn("credits", item.reason)
        self.assertNotIn(TOKEN, item.reason)
        # Arm requires a successful live post; publish another entry first.
        other = self.add_entry(entry_id="calendar-other", caption="Other.", when=self.due)
        self.tweets.status = 201
        self.post_now(other)
        self.arm()
        with self.session_factory() as session:
            run = self.service.run_due(session)
        self.assertEqual(run.processed, 0)  # the failed entry waits for a manual decision
        self.assertEqual(len(self.tweets.calls), 2)

    def test_status_reports_live_and_armed_state(self) -> None:
        with self.session_factory() as session:
            status = self.service.status(session)
        self.assertEqual((status.mode, status.live_available, status.live_armed), ("live", True, False))
        self.assertIn("OFF", status.note)


class ReadyListTests(LiveBase):
    def test_ready_lists_only_postable_unposted_entries(self) -> None:
        good = self.add_entry(entry_id="calendar-good", when=self.due)
        self.add_entry(entry_id="calendar-draft", status="draft", when=self.due)
        future = self.add_entry(entry_id="calendar-future", caption="Later.", when=self.due + timedelta(days=2))
        with self.session_factory() as session:
            ids = [i.calendar_entry_id for i in self.service.ready(session).items]
        self.assertEqual(ids, [good, future])
        self.post_now(good)
        with self.session_factory() as session:
            ids = [i.calendar_entry_id for i in self.service.ready(session).items]
        self.assertEqual(ids, [future])


class LiveApiTests(LiveBase):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(create_app(self.session_factory, publish_service=self.service))
        self.addCleanup(self.client.close)

    def test_post_now_requires_explicit_confirm(self) -> None:
        entry = self.add_entry(when=self.due)
        self.assertEqual(self.client.post("/api/publishing/post-now", json={"calendar_entry_id": entry}).status_code, 422)
        self.assertEqual(
            self.client.post("/api/publishing/post-now", json={"calendar_entry_id": entry, "confirm": False}).status_code, 422
        )
        self.assertEqual(self.tweets.calls, [])
        ok = self.client.post("/api/publishing/post-now", json={"calendar_entry_id": entry, "confirm": True})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["status"], "published")

    def test_run_is_409_until_armed_and_arm_flow_over_http(self) -> None:
        entry = self.add_entry(when=self.due)
        self.assertEqual(self.client.post("/api/publishing/run").status_code, 409)
        self.assertEqual(self.client.post("/api/publishing/arm").status_code, 409)
        self.client.post("/api/publishing/post-now", json={"calendar_entry_id": entry, "confirm": True})
        self.assertTrue(self.client.post("/api/publishing/arm").json()["live_armed"])
        self.assertFalse(self.client.post("/api/publishing/disarm").json()["live_armed"])

    def test_ready_endpoint(self) -> None:
        entry = self.add_entry(when=self.due)
        self.assertEqual([i["calendar_entry_id"] for i in self.client.get("/api/publishing/ready").json()["items"]], [entry])

    def test_unknown_entry_is_409_not_a_crash(self) -> None:
        r = self.client.post("/api/publishing/post-now", json={"calendar_entry_id": "nope", "confirm": True})
        self.assertEqual(r.status_code, 409)


if __name__ == "__main__":
    unittest.main()
