"""Mentions inbox and approve-before-send replies.

Rules (from X's automation policy and our own safety stance):
* only people who mentioned the account are ever replied to,
* one reply per mention, never to the account itself,
* anyone who asks us to stop (or is blocked) never gets a reply,
* every reply is individually approved by a person; nothing is sent automatically,
* replies obey the live-mode and pause switches and the investment-claims filter.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db_models import AppSettingRecord, MentionRecord, ReplyOptOutRecord, XConnectionRecord
from app.models import MentionItem, _reject_unsupported_claims
from app.services.publisher import (
    LivePublishingUnavailable,
    PostRejected,
    PublishService,
)
from app.services.x_connection import XConnectionError, XConnectionService

LOGGER = logging.getLogger("fundly.x")
MENTIONS_URL = "https://api.x.com/2/users/{user_id}/mentions"
SINCE_KEY = "mentions_since_id"
MAX_FETCH = 20  # per click; keeps the per-check cost small and predictable
MAX_REPLY = 280

_OPT_OUT = re.compile(
    r"\b(unsubscribe|opt[\s-]?out|stop\s+(replying|messaging|tweeting|mentioning|contacting)|"
    r"do\s?n[o']?t\s+(reply|message|contact)|no\s+more\s+replies|leave\s+me\s+alone)\b",
    re.IGNORECASE,
)
_HANDLE = re.compile(r"@\w+")

_STATUS_REASONS = {
    401: "X rejected the saved login. Reconnect X.",
    402: "X reports no API credits left. Add credits in the X developer console.",
    403: "X refused the request (permissions or plan limits).",
    429: "X rate limit reached. Try again in a few minutes.",
}


class MentionError(Exception):
    """A safe-to-show failure."""

    def __init__(self, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class FetchResult:
    fetched: int
    new: int
    message: str


@dataclass(frozen=True)
class SendResult:
    item: MentionItem
    sent: bool
    message: str


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def asks_to_stop(text: str) -> bool:
    """True when the mention clearly asks us to stop (a bare 'stop' counts)."""
    stripped = " ".join(_HANDLE.sub("", text).split()).strip(" .!?").lower()
    return stripped in {"stop", "unsubscribe", "opt out", "optout"} or bool(_OPT_OUT.search(text))


def to_item(row: MentionRecord) -> MentionItem:
    return MentionItem(
        id=row.id,
        author_username=row.author_username,
        author_name=row.author_name,
        text=row.text,
        posted_at=_aware(row.posted_at).isoformat(),
        status=row.status,
        draft_reply=row.draft_reply,
        reason=row.reason,
        reply_external_id=row.reply_external_id,
    )


def clean_reply(text: str) -> str:
    """Normalise and validate reply text; raises MentionError with a plain reason."""
    cleaned = " ".join(text.split())
    if not cleaned:
        raise MentionError("The reply is empty.", 422)
    if len(cleaned) > MAX_REPLY:
        raise MentionError(f"The reply is {len(cleaned)} characters; X allows {MAX_REPLY}.", 422)
    try:
        _reject_unsupported_claims(cleaned, "reply")
    except ValueError as error:
        raise MentionError("The reply contains guaranteed-return or unsupported investment claims.", 422) from error
    return cleaned


class MentionsService:
    def __init__(self, x_service: XConnectionService, publish_service: PublishService, http_client_factory=None, clock=None) -> None:
        self._x = x_service
        self._publish = publish_service
        self._client_factory = http_client_factory or (lambda: httpx.Client(timeout=20.0))
        self._now = clock or (lambda: datetime.now(timezone.utc))

    # -- reading ------------------------------------------------------------------
    def list(self, session: Session, limit: int = 100) -> list[MentionItem]:
        rows = session.scalars(select(MentionRecord).order_by(MentionRecord.posted_at.desc()).limit(limit)).all()
        ordered = sorted(rows, key=lambda r: (r.status != "new",))  # stable: new first, newest first inside groups
        return [to_item(r) for r in ordered]

    def _get(self, session: Session, mention_id: str) -> MentionRecord:
        row = session.get(MentionRecord, mention_id)
        if row is None:
            raise MentionError("Mention not found.", 404)
        return row

    # -- fetching -----------------------------------------------------------------
    def fetch(self, session: Session, brand_id: str = "fundly") -> FetchResult:
        connection = session.get(XConnectionRecord, brand_id)
        if connection is None or connection.needs_reconnect:
            raise MentionError("X is not connected. Connect X first.")
        try:
            token = self._x.get_access_token(session, brand_id)
        except XConnectionError as error:
            raise MentionError(str(error), error.status_code) from error
        own_id = connection.x_user_id
        setting = session.get(AppSettingRecord, SINCE_KEY)
        params: dict[str, str | int] = {
            "max_results": MAX_FETCH,
            "expansions": "author_id",
            "user.fields": "username,name",
        }
        if setting is not None and setting.value:
            params["since_id"] = setting.value
        body = self._request(token, own_id, params, "post.fields")

        posts = body.get("data") or []
        users = {str(u["id"]): u for u in (body.get("includes") or {}).get("users", []) if "id" in u}
        optouts = set(session.scalars(select(ReplyOptOutRecord.author_id)).all())
        now = self._now()
        new = 0
        for post in sorted(posts, key=lambda p: int(p["id"])):
            post_id = str(post["id"])
            author_id = str(post.get("author_id", ""))
            if not author_id or author_id == own_id or session.get(MentionRecord, post_id) is not None:
                continue
            user = users.get(author_id, {})
            username = str(user.get("username") or "unknown")[:40]
            text = str(post.get("text", ""))[:1000]
            status, reason = "new", None
            if author_id in optouts:
                status, reason = "skipped", "This person opted out or was blocked earlier."
            elif asks_to_stop(text):
                session.add(ReplyOptOutRecord(author_id=author_id, author_username=username, reason="Asked to stop", created_at=now))
                optouts.add(author_id)
                status, reason = "skipped", "They asked us to stop, so they will not be replied to."
            try:
                posted_at = datetime.fromisoformat(str(post.get("created_at", "")).replace("Z", "+00:00"))
            except ValueError:
                posted_at = now
            session.add(
                MentionRecord(
                    id=post_id, brand_id=brand_id, author_id=author_id, author_username=username,
                    author_name=str(user.get("name") or "")[:100], text=text, posted_at=posted_at, fetched_at=now,
                    status=status, reason=reason, updated_at=now,
                )
            )
            if status == "new":
                new += 1
        newest = (body.get("meta") or {}).get("newest_id")
        if newest:
            if setting is None:
                session.add(AppSettingRecord(key=SINCE_KEY, value=str(newest)))
            else:
                setting.value = str(newest)
        session.commit()
        if not posts:
            message = "No new mentions."
        else:
            message = f"{new} new mention{'' if new == 1 else 's'} to review." if new else "New mentions arrived, but none need a reply."
        return FetchResult(fetched=len(posts), new=new, message=message)

    def _request(self, token: str, user_id: str, params: dict, fields_name: str) -> dict:
        def call(name: str) -> httpx.Response:
            query = {**params, name: "created_at,author_id,text"}
            with self._client_factory() as client:
                return client.get(MENTIONS_URL.format(user_id=user_id), params=query, headers={"Authorization": f"Bearer {token}"})

        try:
            response = call(fields_name)
            if response.status_code == 400 and fields_name == "post.fields":
                response = call("tweet.fields")  # older spelling of the same parameter
        except httpx.HTTPError as error:
            LOGGER.warning("X mentions request failed: %s", type(error).__name__)
            raise MentionError("Could not reach X. Try again shortly.", 502) from error
        if response.status_code != 200:
            LOGGER.warning("X mentions request rejected: HTTP %s", response.status_code)
            reason = _STATUS_REASONS.get(response.status_code, f"X returned HTTP {response.status_code}.")
            raise MentionError(reason, 502)
        try:
            return response.json()
        except ValueError as error:
            raise MentionError("X returned an unreadable answer.", 502) from error

    # -- drafting and decisions -----------------------------------------------------
    def context_for_draft(self, session: Session, mention_id: str) -> tuple[str, str]:
        row = self._get(session, mention_id)
        if row.status not in ("new", "failed"):
            raise MentionError("This mention is already handled.")
        return row.text, row.author_username

    def save_draft(self, session: Session, mention_id: str, text: str) -> MentionItem:
        row = self._get(session, mention_id)
        if row.status not in ("new", "failed"):
            raise MentionError("This mention is already handled.")
        row.draft_reply = clean_reply(text)
        row.updated_at = self._now()
        session.commit()
        return to_item(row)

    def skip(self, session: Session, mention_id: str) -> MentionItem:
        row = self._get(session, mention_id)
        if row.status != "replied":
            row.status, row.reason, row.updated_at = "skipped", "Skipped by you.", self._now()
            session.commit()
        return to_item(row)

    def block(self, session: Session, mention_id: str) -> MentionItem:
        row = self._get(session, mention_id)
        if session.get(ReplyOptOutRecord, row.author_id) is None:
            session.add(ReplyOptOutRecord(author_id=row.author_id, author_username=row.author_username, reason="Blocked by operator", created_at=self._now()))
        if row.status != "replied":
            row.status, row.reason = "skipped", "You blocked replies to this person."
        row.updated_at = self._now()
        session.commit()
        return to_item(row)

    def send(self, session: Session, mention_id: str, text: str) -> SendResult:
        """Send one approved reply. Dry run records nothing and sends nothing."""
        row = self._get(session, mention_id)
        if row.status == "replied":
            raise MentionError("You already replied to this mention.")
        if session.get(ReplyOptOutRecord, row.author_id) is not None:
            raise MentionError("This person opted out or was blocked, so no reply can be sent.")
        cleaned = clean_reply(text)
        row.draft_reply = cleaned
        if self._publish.is_paused(session):
            session.commit()
            raise MentionError("Publishing is paused. Resume it first.")
        try:
            poster, _gated = self._publish._resolve_poster()
        except LivePublishingUnavailable:
            session.commit()
            raise MentionError("X_PUBLISH_MODE is set to live, but live posting is not set up.", 503)
        if poster.mode != "live":
            session.commit()
            return SendResult(to_item(row), False, "Dry run: nothing was sent to X. Your reply text is saved.")
        try:
            result = poster.post(cleaned, reply_to=row.id)
        except PostRejected as error:
            row.status, row.reason = "failed", error.reason[:240]
            row.updated_at = self._now()
            session.commit()
            return SendResult(to_item(row), False, error.reason)
        except Exception as error:  # never store provider text or secrets
            row.status, row.reason = "failed", f"Reply failed ({type(error).__name__})."
            row.updated_at = self._now()
            session.commit()
            return SendResult(to_item(row), False, row.reason)
        row.status, row.reason, row.reply_external_id = "replied", None, result.external_id[:32]
        row.updated_at = self._now()
        session.commit()
        return SendResult(to_item(row), True, "Reply sent.")
