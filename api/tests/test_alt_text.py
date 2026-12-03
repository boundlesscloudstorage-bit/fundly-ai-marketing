import json
import unittest

import httpx

from app.services.publisher import PostImage
from app.services.x_poster import XPoster

TOKEN = "alt-token-VALUE"


class Recorder:
    def __init__(self, metadata_status=200):
        self.calls = []
        self.metadata_status = metadata_status

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/2/media/upload":
            return httpx.Response(200, json={"data": {"id": "123456789"}})
        if request.url.path == "/2/media/metadata":
            return httpx.Response(self.metadata_status, json={"data": {"id": "123456789"}})
        return httpx.Response(201, json={"data": {"id": "999"}})

    def poster(self):
        return XPoster(lambda: TOKEN, lambda: httpx.Client(transport=httpx.MockTransport(self.handler)))

    def paths(self):
        return [call.url.path for call in self.calls]


class AltTextTests(unittest.TestCase):
    def image(self, alt):
        return PostImage(data=b"\x89PNG", content_type="image/png", alt_text=alt)

    def test_alt_text_sent_between_upload_and_post(self):
        rec = Recorder()
        rec.poster().post("hi", image=self.image("A purple poster about saving"))
        self.assertEqual(rec.paths(), ["/2/media/upload", "/2/media/metadata", "/2/tweets"])
        body = json.loads(rec.calls[1].content)
        self.assertEqual(body, {"id": "123456789", "metadata": {"alt_text": {"text": "A purple poster about saving"}}})
        self.assertEqual(rec.calls[1].headers["authorization"], f"Bearer {TOKEN}")

    def test_blank_alt_text_skips_the_call(self):
        rec = Recorder()
        rec.poster().post("hi", image=self.image("   "))
        self.assertEqual(rec.paths(), ["/2/media/upload", "/2/tweets"])

    def test_alt_text_failure_does_not_block_the_post(self):
        rec = Recorder(metadata_status=403)
        result = rec.poster().post("hi", image=self.image("desc"))
        self.assertEqual(result.external_id, "999")
        self.assertEqual(rec.paths(), ["/2/media/upload", "/2/media/metadata", "/2/tweets"])

    def test_long_alt_text_trimmed_to_1000(self):
        rec = Recorder()
        rec.poster().post("hi", image=self.image("a" * 1500))
        sent = json.loads(rec.calls[1].content)["metadata"]["alt_text"]["text"]
        self.assertEqual(len(sent), 1000)


if __name__ == "__main__":
    unittest.main()
