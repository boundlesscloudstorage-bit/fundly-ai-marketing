"""Connect a brand to X with OAuth 2.0 Authorization Code + PKCE.

Tokens are encrypted at rest (Fernet) with `X_TOKEN_KEY`. Nothing here logs or
returns a token, client secret or authorization code.

Endpoints follow X's current docs: authorize at https://x.com/i/oauth2/authorize,
tokens at https://api.x.com/2/oauth2/token. The authorization code expires 30
seconds after X hands it over, so it is exchanged immediately.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.config import XSettings
from app.db_models import XConnectionRecord, XOAuthStateRecord

LOGGER = logging.getLogger("fundly.x")

AUTHORIZE_URL = "https://x.com/i/oauth2/authorize"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
ME_URL = "https://api.x.com/2/users/me"
SCOPES = ("tweet.read", "tweet.write", "users.read", "media.write", "offline.access")
STATE_TTL = timedelta(minutes=10)
REFRESH_MARGIN = timedelta(minutes=2)


class XConnectionError(Exception):
    """A safe-to-show failure; the message never contains secrets."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class XNotConfigured(XConnectionError):
    def __init__(self) -> None:
        super().__init__(
            "X sign-in is not configured. Set X_CLIENT_ID, X_CLIENT_SECRET and X_TOKEN_KEY in api/.env.",
            status_code=503,
        )


def generate_token_key() -> str:
    return Fernet.generate_key().decode("ascii")


class TokenCipher:
    def __init__(self, key: str) -> None:
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, TypeError) as error:
            raise XConnectionError("X_TOKEN_KEY is not a valid key.", status_code=503) from error

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode("ascii")).decode("utf-8")
        except InvalidToken as error:
            raise XConnectionError(
                "Stored X tokens cannot be read with the current X_TOKEN_KEY. Reconnect X.", status_code=409
            ) from error


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class XConnectionService:
    def __init__(self, settings: XSettings, http_client_factory=None, clock=None) -> None:
        self.settings = settings
        self._client_factory = http_client_factory or (lambda: httpx.Client(timeout=15.0))
        self._now = clock or (lambda: datetime.now(timezone.utc))

    # -- sign-in -----------------------------------------------------------------
    def _require_configured(self) -> TokenCipher:
        if not self.settings.configured:
            raise XNotConfigured()
        return TokenCipher(self.settings.token_key)

    def start_authorization(self, session: Session, brand_id: str = "fundly") -> str:
        self._require_configured()
        now = self._now()
        for stale in session.query(XOAuthStateRecord).filter(XOAuthStateRecord.created_at < now - STATE_TTL):
            session.delete(stale)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        session.add(XOAuthStateRecord(state=state, brand_id=brand_id, code_verifier=verifier, created_at=now))
        session.commit()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.settings.client_id,
                "redirect_uri": self.settings.redirect_uri,
                "scope": " ".join(SCOPES),
                "state": state,
                "code_challenge": _challenge(verifier),
                "code_challenge_method": "S256",
            },
            quote_via=quote,
        )
        return f"{AUTHORIZE_URL}?{query}"

    def complete_authorization(self, session: Session, *, state: str, code: str) -> XConnectionRecord:
        cipher = self._require_configured()
        record = session.get(XOAuthStateRecord, state)
        if record is None:
            raise XConnectionError("This sign-in link is unknown or was already used. Start again.", status_code=400)
        verifier, brand_id, created = record.code_verifier, record.brand_id, _utc(record.created_at)
        session.delete(record)  # single use, even if the rest fails
        session.commit()
        if self._now() - created > STATE_TTL:
            raise XConnectionError("This sign-in link expired. Start again.", status_code=400)

        token = self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.settings.redirect_uri,
                "code_verifier": verifier,
                "client_id": self.settings.client_id,
            }
        )
        user = self._fetch_me(token["access_token"])
        now = self._now()
        row = session.get(XConnectionRecord, brand_id)
        if row is None:
            row = XConnectionRecord(brand_id=brand_id, connected_at=now)
            session.add(row)
        row.x_user_id = str(user["id"])
        row.x_username = str(user["username"])
        self._store_tokens(row, cipher, token, now)
        row.needs_reconnect = False
        session.commit()
        return row

    # -- tokens ------------------------------------------------------------------
    def _store_tokens(self, row: XConnectionRecord, cipher: TokenCipher, token: dict, now: datetime) -> None:
        row.access_token_enc = cipher.encrypt(token["access_token"])
        refresh = token.get("refresh_token")
        if refresh:
            row.refresh_token_enc = cipher.encrypt(refresh)
        row.scope = str(token.get("scope") or row.scope or "")[:300]
        row.expires_at = now + timedelta(seconds=int(token.get("expires_in") or 7200))
        row.updated_at = now

    def get_access_token(self, session: Session, brand_id: str = "fundly") -> str:
        """Return a valid access token, refreshing it first when it is about to expire."""
        cipher = self._require_configured()
        row = session.get(XConnectionRecord, brand_id)
        if row is None or row.needs_reconnect:
            raise XConnectionError("X is not connected. Connect X first.", status_code=409)
        if _utc(row.expires_at) - self._now() > REFRESH_MARGIN:
            return cipher.decrypt(row.access_token_enc)
        if not row.refresh_token_enc:
            row.needs_reconnect = True
            session.commit()
            raise XConnectionError("X access expired and cannot be refreshed. Reconnect X.", status_code=409)
        try:
            token = self._token_request(
                {
                    "grant_type": "refresh_token",
                    "refresh_token": cipher.decrypt(row.refresh_token_enc),
                    "client_id": self.settings.client_id,
                }
            )
        except XConnectionError as error:
            if error.status_code == 400:  # refresh token revoked or already used
                row.needs_reconnect = True
                session.commit()
                raise XConnectionError("X refused the saved login. Reconnect X.", status_code=409) from error
            raise
        self._store_tokens(row, cipher, token, self._now())
        session.commit()
        return token["access_token"]

    def status(self, session: Session, brand_id: str = "fundly") -> dict:
        row = session.get(XConnectionRecord, brand_id)
        return {
            "configured": self.settings.configured,
            "connected": row is not None and not row.needs_reconnect,
            "needs_reconnect": bool(row and row.needs_reconnect),
            "username": row.x_username if row else None,
            "scopes": row.scope.split() if row and row.scope else [],
            "connected_at": _utc(row.connected_at) if row else None,
        }

    def disconnect(self, session: Session, brand_id: str = "fundly") -> None:
        row = session.get(XConnectionRecord, brand_id)
        if row is not None:
            session.delete(row)
            session.commit()

    # -- HTTP --------------------------------------------------------------------
    def _token_request(self, data: dict) -> dict:
        auth = (self.settings.client_id, self.settings.client_secret)
        try:
            with self._client_factory() as client:
                response = client.post(TOKEN_URL, data=data, auth=auth)
        except httpx.HTTPError as error:
            LOGGER.warning("X token request failed: %s", type(error).__name__)
            raise XConnectionError("Could not reach X. Try again shortly.") from error
        if response.status_code != 200:
            LOGGER.warning("X token request rejected: HTTP %s", response.status_code)
            code = 400 if response.status_code in (400, 401) else 502
            raise XConnectionError(f"X rejected the sign-in (HTTP {response.status_code}).", status_code=code)
        body = response.json()
        if not body.get("access_token"):
            raise XConnectionError("X returned no access token.")
        return body

    def _fetch_me(self, access_token: str) -> dict:
        try:
            with self._client_factory() as client:
                response = client.get(ME_URL, headers={"Authorization": f"Bearer {access_token}"})
        except httpx.HTTPError as error:
            raise XConnectionError("Could not reach X. Try again shortly.") from error
        data = response.json().get("data") if response.status_code == 200 else None
        if not data or "id" not in data or "username" not in data:
            raise XConnectionError(f"Could not read the X account (HTTP {response.status_code}).")
        return data
