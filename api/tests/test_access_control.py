import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_publisher import PublisherBase


class AccessControlTests(PublisherBase):
    def client(self, key="s3cret-key"):
        env = {"API_ACCESS_KEY": key} if key else {"API_ACCESS_KEY": ""}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        return TestClient(create_app(self.session_factory))

    def test_open_when_no_key_is_configured(self):
        self.assertEqual(self.client(key="").get("/api/publishing/status").status_code, 200)

    def test_requests_without_or_with_wrong_key_are_refused(self):
        client = self.client()
        for headers in ({}, {"X-Api-Key": "nope"}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic s3cret-key"}):
            response = client.get("/api/publishing/status", headers=headers)
            self.assertEqual(response.status_code, 401, headers)
            self.assertNotIn("s3cret", response.text)

    def test_correct_key_works_in_both_header_styles(self):
        client = self.client()
        self.assertEqual(client.get("/api/publishing/status", headers={"X-Api-Key": "s3cret-key"}).status_code, 200)
        self.assertEqual(client.get("/api/publishing/status", headers={"Authorization": "Bearer s3cret-key"}).status_code, 200)

    def test_post_now_style_actions_are_protected_too(self):
        client = self.client()
        self.assertEqual(client.post("/api/publishing/run").status_code, 401)
        self.assertEqual(client.post("/api/link-tracking", json={"enabled": True}).status_code, 401)

    def test_health_and_x_callback_stay_open(self):
        client = self.client()
        self.assertEqual(client.get("/health").status_code, 200)
        # The callback is not blocked by the key; it fails on its own state check instead.
        self.assertNotEqual(client.get("/api/x/callback?code=a&state=b", follow_redirects=False).status_code, 401)

    def test_refusals_still_carry_cors_headers_for_the_dashboard(self):
        client = self.client()
        response = client.get("/api/publishing/status", headers={"Origin": "http://localhost:3000"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers.get("access-control-allow-origin"), "http://localhost:3000")

    def test_extra_cors_origin_from_env(self):
        with mock.patch.dict(os.environ, {"CORS_ORIGINS": "https://dash.example.com", "API_ACCESS_KEY": ""}):
            client = TestClient(create_app(self.session_factory))
            response = client.get("/health", headers={"Origin": "https://dash.example.com"})
        self.assertEqual(response.headers.get("access-control-allow-origin"), "https://dash.example.com")


if __name__ == "__main__":
    unittest.main()
