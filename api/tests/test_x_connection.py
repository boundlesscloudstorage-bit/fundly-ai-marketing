import base64
import hashlib
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.pool import StaticPool

from app.config import XSettings
from app.database import create_session_factory
from app.db_models import XConnectionRecord, XOAuthStateRecord
from app.main import create_app
from app.services.x_connection import (
    SCOPES,
    TokenCipher,
    XConnectionError,
    XConnectionService,
    generate_token_key,
)

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
SECRET = "client-secret-VALUE"
ACCESS = "access-token-VALUE"
REFRESH = "refresh-token-VALUE"


class FakeX:
    """Stands in for api.x.com so no test touches the network."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.token_status = 200
        self.token_body = {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 7200, "scope": " ".join(SCOPES)}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/2/oauth2/token":
            return httpx.Response(self.token_status, json=self.token_body if self.token_status == 200 else {"error": "invalid_request"})
        if request.url.path == "/2/users/me":
            return httpx.Response(200, json={"data": {"id": "42", "username": "fundlyai"}})
        return httpx.Response(404)

    def factory(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler))


class XBase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        config.attributes["database_url"] = "sqlite://"
        connection = self.engine.connect()
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        connection.close()
        self.session_factory = create_session_factory(self.engine)
        self.fake = FakeX()
        self.clock = [NOW]
        self.settings = XSettings(client_id="cid", client_secret=SECRET, token_key=generate_token_key())
        self.service = XConnectionService(self.settings, self.fake.factory, clock=lambda: self.clock[0])

    def tearDown(self) -> None:
        self.engine.dispose()

    def sign_in(self, session):
        url = self.service.start_authorization(session)
        state = parse_qs(urlparse(url).query)["state"][0]
        self.service.complete_authorization(session, state=state, code="the-code")
        return url, state


class SignInTests(XBase):
    def test_authorize_url_uses_pkce_and_required_scopes(self) -> None:
        with self.session_factory() as session:
            url = self.service.start_authorization(session)
            query = parse_qs(urlparse(url).query)
            self.assertEqual(urlparse(url).netloc, "x.com")
            self.assertEqual(query["response_type"], ["code"])
            self.assertEqual(query["code_challenge_method"], ["S256"])
            self.assertEqual(set(query["scope"][0].split()), set(SCOPES))
            self.assertEqual(query["redirect_uri"], ["http://localhost:8000/api/x/callback"])
            self.assertNotIn(SECRET, url)
            verifier = session.get(XOAuthStateRecord, query["state"][0]).code_verifier
            expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            self.assertEqual(query["code_challenge"], [expected])
            self.assertTrue(43 <= len(verifier) <= 128)

    def test_callback_stores_encrypted_tokens_and_identity(self) -> None:
        with self.session_factory() as session:
            self.sign_in(session)
            row = session.get(XConnectionRecord, "fundly")
            self.assertEqual(row.x_username, "fundlyai")
            self.assertNotIn(ACCESS, row.access_token_enc)
            self.assertNotIn(REFRESH, row.refresh_token_enc)
            cipher = TokenCipher(self.settings.token_key)
            self.assertEqual(cipher.decrypt(row.access_token_enc), ACCESS)
            status = self.service.status(session)
            self.assertTrue(status["connected"])
            self.assertEqual(status["username"], "fundlyai")
            raw = session.execute(text("select access_token_enc, refresh_token_enc from x_connections")).one()
            self.assertFalse(any(ACCESS in v or REFRESH in v for v in raw))

    def test_token_request_sends_verifier_and_basic_auth(self) -> None:
        with self.session_factory() as session:
            self.sign_in(session)
        request = next(c for c in self.fake.calls if c.url.path == "/2/oauth2/token")
        form = parse_qs(request.content.decode())
        self.assertEqual(form["grant_type"], ["authorization_code"])
        self.assertEqual(form["code"], ["the-code"])
        self.assertIn("code_verifier", form)
        self.assertTrue(request.headers["authorization"].startswith("Basic "))

    def test_state_is_single_use_and_unknown_state_rejected(self) -> None:
        with self.session_factory() as session:
            _, state = self.sign_in(session)
            with self.assertRaises(XConnectionError):
                self.service.complete_authorization(session, state=state, code="again")
            with self.assertRaises(XConnectionError):
                self.service.complete_authorization(session, state="forged", code="x")

    def test_expired_state_rejected(self) -> None:
        with self.session_factory() as session:
            url = self.service.start_authorization(session)
            state = parse_qs(urlparse(url).query)["state"][0]
            self.clock[0] = NOW + timedelta(minutes=11)
            with self.assertRaises(XConnectionError):
                self.service.complete_authorization(session, state=state, code="c")
            self.assertIsNone(session.get(XConnectionRecord, "fundly"))

    def test_rejected_token_exchange_stores_nothing_and_leaks_nothing(self) -> None:
        self.fake.token_status = 400
        with self.session_factory() as session:
            with self.assertRaises(XConnectionError) as ctx:
                self.sign_in(session)
            self.assertNotIn(SECRET, str(ctx.exception))
            self.assertIsNone(session.get(XConnectionRecord, "fundly"))

    def test_not_configured_refuses(self) -> None:
        service = XConnectionService(XSettings(), self.fake.factory)
        with self.session_factory() as session, self.assertRaises(XConnectionError) as ctx:
            service.start_authorization(session)
        self.assertEqual(ctx.exception.status_code, 503)


class RefreshTests(XBase):
    def test_fresh_token_is_returned_without_refresh(self) -> None:
        with self.session_factory() as session:
            self.sign_in(session)
            before = len(self.fake.calls)
            self.assertEqual(self.service.get_access_token(session), ACCESS)
            self.assertEqual(len(self.fake.calls), before)

    def test_expiring_token_is_refreshed_and_rotated(self) -> None:
        with self.session_factory() as session:
            self.sign_in(session)
            self.fake.token_body = {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 7200}
            self.clock[0] = NOW + timedelta(hours=1, minutes=59)
            self.assertEqual(self.service.get_access_token(session), "new-access")
            row = session.get(XConnectionRecord, "fundly")
            cipher = TokenCipher(self.settings.token_key)
            self.assertEqual(cipher.decrypt(row.refresh_token_enc), "new-refresh")
            form = parse_qs([c for c in self.fake.calls if c.url.path == "/2/oauth2/token"][-1].content.decode())
            self.assertEqual(form["grant_type"], ["refresh_token"])

    def test_revoked_refresh_marks_reconnect_needed(self) -> None:
        with self.session_factory() as session:
            self.sign_in(session)
            self.fake.token_status = 400
            self.clock[0] = NOW + timedelta(hours=3)
            with self.assertRaises(XConnectionError):
                self.service.get_access_token(session)
            self.assertTrue(self.service.status(session)["needs_reconnect"])
            self.assertFalse(self.service.status(session)["connected"])

    def test_wrong_key_is_reported_not_crashed(self) -> None:
        with self.session_factory() as session:
            self.sign_in(session)
            other = XConnectionService(
                XSettings(client_id="cid", client_secret=SECRET, token_key=generate_token_key()), self.fake.factory,
                clock=lambda: NOW,
            )
            with self.assertRaises(XConnectionError):
                other.get_access_token(session)


class ApiTests(XBase):
    def setUp(self) -> None:
        super().setUp()
        self.client = TestClient(
            create_app(session_factory=self.session_factory, x_service=self.service), follow_redirects=False
        )

    def test_status_connect_callback_disconnect_flow(self) -> None:
        self.assertFalse(self.client.get("/api/x/status").json()["connected"])
        url = self.client.post("/api/x/connect").json()["authorize_url"]
        state = parse_qs(urlparse(url).query)["state"][0]
        done = self.client.get("/api/x/callback", params={"state": state, "code": "c"})
        self.assertEqual(done.status_code, 303)
        self.assertTrue(done.headers["location"].endswith("/?x=connected"))
        status = self.client.get("/api/x/status").json()
        self.assertEqual(status["username"], "fundlyai")
        self.assertNotIn(ACCESS, self.client.get("/api/x/status").text)
        self.assertFalse(self.client.post("/api/x/disconnect").json()["connected"])

    def test_denied_and_bad_callbacks_redirect_safely(self) -> None:
        denied = self.client.get("/api/x/callback", params={"error": "access_denied", "state": "s"})
        self.assertTrue(denied.headers["location"].endswith("/?x=denied"))
        bad = self.client.get("/api/x/callback", params={"state": "forged", "code": "c"})
        self.assertIn("x=error", bad.headers["location"])

    def test_connect_without_configuration_is_503(self) -> None:
        client = TestClient(create_app(session_factory=self.session_factory, x_service=XConnectionService(XSettings())))
        self.assertEqual(client.post("/api/x/connect").status_code, 503)
        self.assertFalse(client.get("/api/x/status").json()["configured"])


if __name__ == "__main__":
    unittest.main()
