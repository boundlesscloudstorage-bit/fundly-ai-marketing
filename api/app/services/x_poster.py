"""Live X poster: publishes text with POST https://api.x.com/2/tweets.

Failures become short, plain reasons (`PostRejected`) that never contain tokens
or raw provider text, so they are safe to store in the publish log.
"""

from __future__ import annotations

import logging
from typing import Callable

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.services.publisher import PostImage, PostRejected, PostResult
from app.services.x_connection import XConnectionError, XConnectionService

LOGGER = logging.getLogger("fundly.x")
TWEETS_URL = "https://api.x.com/2/tweets"
MEDIA_URL = "https://api.x.com/2/media/upload"
MEDIA_METADATA_URL = "https://api.x.com/2/media/metadata"

_REASONS = {
    401: "X rejected the saved login. Reconnect X.",
    402: "X reports no API credits left. Add credits in the X developer console.",
    403: "X refused this post (a duplicate, a permission or a plan limit).",
    429: "X rate limit reached. Try again later.",
}


class XPoster:
    mode = "live"

    def __init__(self, token_provider: Callable[[], str], http_client_factory=None) -> None:
        self._token = token_provider
        self._client_factory = http_client_factory or (lambda: httpx.Client(timeout=20.0))

    def _reason(self, status_code: int, what: str) -> str:
        return _REASONS.get(status_code, f"X returned HTTP {status_code} for the {what}.")

    def _upload_image(self, client: httpx.Client, token: str, image: PostImage) -> str:
        extension = "png" if image.content_type == "image/png" else "jpg"
        response = client.post(
            MEDIA_URL,
            headers={"Authorization": f"Bearer {token}"},
            data={"media_category": "tweet_image"},
            files={"media": (f"poster.{extension}", image.data, image.content_type)},
        )
        if response.status_code not in (200, 201):
            LOGGER.warning("X image upload rejected: HTTP %s", response.status_code)
            raise PostRejected("Image upload failed. " + self._reason(response.status_code, "image upload"))
        try:
            return str(response.json()["data"]["id"])
        except (ValueError, KeyError, TypeError) as error:
            raise PostRejected("Image upload failed: X returned no media id.") from error

    def _attach_alt_text(self, client: httpx.Client, token: str, media_id: str, alt_text: str) -> None:
        """Best effort: a missing description must never block a post the person already approved."""
        text = " ".join(alt_text.split())[:1000]
        if not text:
            return
        try:
            response = client.post(
                MEDIA_METADATA_URL,
                json={"id": media_id, "metadata": {"alt_text": {"text": text}}},
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as error:
            LOGGER.warning("X alt text request failed: %s", type(error).__name__)
            return
        if response.status_code not in (200, 201):
            LOGGER.warning("X alt text rejected: HTTP %s", response.status_code)

    def post(self, text: str, image: PostImage | None = None, reply_to: str | None = None) -> PostResult:
        try:
            token = self._token()
        except XConnectionError as error:
            raise PostRejected(str(error)) from error
        body: dict = {"text": text}
        if reply_to is not None:
            body["reply"] = {"in_reply_to_tweet_id": reply_to}
        try:
            with self._client_factory() as client:
                if image is not None:
                    # If the upload fails nothing is posted; if the post fails the unused upload just expires.
                    media_id = self._upload_image(client, token, image)
                    self._attach_alt_text(client, token, media_id, image.alt_text)
                    body["media"] = {"media_ids": [media_id]}
                response = client.post(TWEETS_URL, json=body, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as error:
            LOGGER.warning("X post request failed: %s", type(error).__name__)
            # The post may or may not have reached X; never retry blindly.
            raise PostRejected("Could not confirm the post with X. Check x.com before posting again.") from error
        if response.status_code not in (200, 201):
            LOGGER.warning("X post rejected: HTTP %s", response.status_code)
            raise PostRejected(self._reason(response.status_code, "post"))
        try:
            tweet_id = str(response.json()["data"]["id"])
        except (ValueError, KeyError, TypeError) as error:
            raise PostRejected("X accepted the post but returned no post id. Check x.com.") from error
        return PostResult(external_id=tweet_id)


def build_live_poster_factory(
    session_factory: sessionmaker[Session], x_service: XConnectionService, http_client_factory=None
) -> Callable[[], XPoster]:
    """A factory so each run gets a poster that opens its own short session for the token."""

    def token_provider() -> str:
        with session_factory() as session:
            return x_service.get_access_token(session)

    return lambda: XPoster(token_provider, http_client_factory)
