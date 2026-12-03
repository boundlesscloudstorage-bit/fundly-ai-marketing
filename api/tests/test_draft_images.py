import base64
import json
import unittest
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.publisher import PostImage, PostRejected, PublishService
from app.services.x_poster import XPoster
from tests.test_live_posting import LiveBase, TOKEN
from tests.test_publisher import PublisherBase

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPG = b"\xff\xd8\xff\xe0" + b"0" * 64


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class ImageApiTests(PublisherBase):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(create_app(self.session_factory))
        self.addCleanup(self.client.close)
        self.entry = self.add_entry(when=datetime.now(timezone.utc) - timedelta(minutes=1))
        self.draft = f"draft-{self.entry}"

    def upload(self, data: str, alt: str = "A poster", draft: str | None = None):
        return self.client.post(f"/api/drafts/{draft or self.draft}/image", json={"data_base64": data, "alt_text": alt})

    def test_attach_get_info_replace_and_delete(self) -> None:
        self.assertFalse(self.client.get(f"/api/drafts/{self.draft}/image/info").json()["has_image"])
        result = self.upload(b64(PNG), "  Fundly   poster ")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"has_image": True, "content_type": "image/png", "size_bytes": len(PNG), "alt_text": "Fundly poster"})
        got = self.client.get(f"/api/drafts/{self.draft}/image")
        self.assertEqual((got.status_code, got.headers["content-type"], got.content), (200, "image/png", PNG))
        self.assertEqual(self.upload(b64(JPG)).json()["content_type"], "image/jpeg")  # replaces
        self.assertFalse(self.client.delete(f"/api/drafts/{self.draft}/image").json()["has_image"])
        self.assertEqual(self.client.get(f"/api/drafts/{self.draft}/image").status_code, 404)

    def test_rejects_bad_input(self) -> None:
        self.assertEqual(self.upload(b64(b"<svg></svg> not an image")).status_code, 422)
        self.assertEqual(self.upload("!!!not base64!!!").status_code, 422)
        self.assertEqual(self.upload(b64(PNG + b"0" * (5 * 1024 * 1024))).status_code, 422)
        self.assertEqual(self.upload(b64(PNG), draft="missing").status_code, 404)

    def test_ready_list_reports_image_and_draft_id(self) -> None:
        item = self.client.get("/api/publishing/ready").json()["items"][0]
        self.assertEqual((item["draft_id"], item["has_image"]), (self.draft, False))
        self.upload(b64(PNG))
        self.assertTrue(self.client.get("/api/publishing/ready").json()["items"][0]["has_image"])

    def test_dry_run_post_with_image_records_without_network(self) -> None:
        self.upload(b64(PNG))
        with self.session_factory() as session:
            item = PublishService().post_now(session, self.entry)
        self.assertEqual(item.status, "dry_run")


class FakeX:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.media_status = 200
        self.tweet_status = 201

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/2/media/upload":
            if self.media_status != 200:
                return httpx.Response(self.media_status, json={})
            return httpx.Response(200, json={"data": {"id": "m-123", "media_key": "3_1"}})
        if self.tweet_status != 201:
            return httpx.Response(self.tweet_status, json={})
        return httpx.Response(201, json={"data": {"id": "t-999"}})

    def factory(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler))


class XPosterImageTests(unittest.TestCase):
    def test_uploads_image_then_posts_with_media_id(self) -> None:
        fake = FakeX()
        result = XPoster(lambda: TOKEN, fake.factory).post("Hello", image=PostImage(PNG, "image/png", "alt"))
        self.assertEqual(result.external_id, "t-999")
        upload, metadata, tweet = fake.calls
        self.assertEqual(metadata.url.path, "/2/media/metadata")
        self.assertEqual(upload.url.path, "/2/media/upload")
        self.assertEqual(upload.headers["authorization"], f"Bearer {TOKEN}")
        self.assertIn(b'name="media_category"', upload.content)
        self.assertIn(b"tweet_image", upload.content)
        self.assertIn(PNG, upload.content)
        self.assertEqual(json.loads(tweet.content), {"text": "Hello", "media": {"media_ids": ["m-123"]}})

    def test_failed_upload_posts_nothing(self) -> None:
        for status, fragment in ((402, "credits"), (403, "refused"), (400, "HTTP 400")):
            fake = FakeX()
            fake.media_status = status
            with self.assertRaises(PostRejected) as ctx:
                XPoster(lambda: TOKEN, fake.factory).post("Hello", image=PostImage(PNG, "image/png"))
            self.assertTrue(ctx.exception.reason.startswith("Image upload failed."))
            self.assertIn(fragment, ctx.exception.reason)
            self.assertEqual([c.url.path for c in fake.calls], ["/2/media/upload"])

    def test_text_only_post_does_not_upload(self) -> None:
        fake = FakeX()
        XPoster(lambda: TOKEN, fake.factory).post("Hello")
        self.assertEqual([c.url.path for c in fake.calls], ["/2/tweets"])


class LiveImageFlowTests(LiveBase):
    def test_manual_live_post_sends_the_draft_image(self) -> None:
        fake = FakeX()
        from app.services.x_poster import XPoster as Poster

        self.service = PublishService(live_poster_factory=lambda: Poster(self.token, fake.factory))
        entry = self.add_entry(when=self.due)
        client = TestClient(create_app(self.session_factory, publish_service=self.service))
        client.post(f"/api/drafts/draft-{entry}/image", json={"data_base64": b64(PNG), "alt_text": "x"})
        item = self.post_now(entry)
        client.close()
        self.assertEqual((item.status, item.external_id), ("published", "t-999"))
        self.assertEqual([c.url.path for c in fake.calls], ["/2/media/upload", "/2/media/metadata", "/2/tweets"])
        self.assertEqual(json.loads(fake.calls[2].content)["media"], {"media_ids": ["m-123"]})

    def test_image_failure_is_logged_plainly_and_nothing_is_posted(self) -> None:
        fake = FakeX()
        fake.media_status = 402
        self.service = PublishService(live_poster_factory=lambda: XPoster(self.token, fake.factory))
        entry = self.add_entry(when=self.due)
        client = TestClient(create_app(self.session_factory, publish_service=self.service))
        client.post(f"/api/drafts/draft-{entry}/image", json={"data_base64": b64(PNG)})
        item = self.post_now(entry)
        client.close()
        self.assertEqual(item.status, "failed")
        self.assertIn("Image upload failed", item.reason)
        self.assertNotIn("/2/tweets", [c.url.path for c in fake.calls])


if __name__ == "__main__":
    unittest.main()
