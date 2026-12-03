"""Real performance numbers for posts we published to X.

Reads each live-published post's public metrics (`GET /2/tweets?ids=...`, with
`public_metrics`) and stores one snapshot per post per day. X bills reads per post
and de-duplicates within a day, so refreshing twice in a day costs nothing extra.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db_models import MentionRecord, PostMetricRecord, PublishLogRecord, XConnectionRecord
from app.models import AnalyticsPostItem, AnalyticsRefreshResponse, AnalyticsSummaryResponse, AnalyticsTotals
from app.services.x_connection import XConnectionError, XConnectionService

LOGGER = logging.getLogger("fundly.x")
LOOKUP_URL = "https://api.x.com/2/tweets"
MAX_POSTS = 100  # X's per-request limit, and a ceiling on cost per refresh

_STATUS_REASONS = {
    401: "X rejected the saved login. Reconnect X.",
    402: "X reports no API credits left. Add credits in the X developer console.",
    403: "X refused the request (permissions or plan limits).",
    429: "X rate limit reached. Try again in a few minutes.",
}


class AnalyticsError(Exception):
    def __init__(self, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.status_code = status_code


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


class AnalyticsService:
    def __init__(self, x_service: XConnectionService, http_client_factory=None, clock=None) -> None:
        self._x = x_service
        self._client_factory = http_client_factory or (lambda: httpx.Client(timeout=20.0))
        self._now = clock or (lambda: datetime.now(timezone.utc))

    def _live_posts(self, session: Session) -> list[PublishLogRecord]:
        return list(
            session.scalars(
                select(PublishLogRecord)
                .where(
                    PublishLogRecord.mode == "live",
                    PublishLogRecord.status == "published",
                    PublishLogRecord.external_id.is_not(None),
                )
                .order_by(PublishLogRecord.created_at.desc())
                .limit(MAX_POSTS)
            ).all()
        )

    def refresh(self, session: Session, brand_id: str = "fundly") -> AnalyticsRefreshResponse:
        posts = self._live_posts(session)
        if not posts:
            return AnalyticsRefreshResponse(updated=0, missing=0, message="No live posts yet. Numbers appear after your first post.")
        connection = session.get(XConnectionRecord, brand_id)
        if connection is None or connection.needs_reconnect:
            raise AnalyticsError("X is not connected. Connect X first.")
        try:
            token = self._x.get_access_token(session, brand_id)
        except XConnectionError as error:
            raise AnalyticsError(str(error), error.status_code) from error

        ids = [p.external_id for p in posts if p.external_id]
        body = self._lookup(token, ids)
        now = self._now()
        today = now.date()
        found = set()
        for item in body.get("data") or []:
            post_id = str(item.get("id", ""))
            metrics = item.get("public_metrics") or {}
            if not post_id:
                continue
            found.add(post_id)
            row = session.get(PostMetricRecord, (post_id, today))
            if row is None:
                row = PostMetricRecord(post_id=post_id, captured_on=today)
                session.add(row)
            row.impressions = int(metrics.get("impression_count", 0) or 0)
            row.likes = int(metrics.get("like_count", 0) or 0)
            row.replies = int(metrics.get("reply_count", 0) or 0)
            row.reposts = int(metrics.get("retweet_count", 0) or 0)
            row.quotes = int(metrics.get("quote_count", 0) or 0)
            row.bookmarks = int(metrics.get("bookmark_count", 0) or 0)
            row.captured_at = now
        session.commit()
        missing = len(set(ids) - found)
        message = f"Updated numbers for {len(found)} post{'' if len(found) == 1 else 's'}."
        if missing:
            message += f" {missing} could not be found on X (deleted or hidden)."
        return AnalyticsRefreshResponse(updated=len(found), missing=missing, message=message)

    def _lookup(self, token: str, ids: list[str]) -> dict:
        def call(name: str) -> httpx.Response:
            with self._client_factory() as client:
                return client.get(
                    LOOKUP_URL,
                    params={"ids": ",".join(ids), name: "public_metrics,created_at"},
                    headers={"Authorization": f"Bearer {token}"},
                )

        try:
            response = call("post.fields")
            if response.status_code == 400:
                response = call("tweet.fields")  # older spelling of the same parameter
        except httpx.HTTPError as error:
            LOGGER.warning("X metrics request failed: %s", type(error).__name__)
            raise AnalyticsError("Could not reach X. Try again shortly.", 502) from error
        if response.status_code != 200:
            LOGGER.warning("X metrics request rejected: HTTP %s", response.status_code)
            raise AnalyticsError(_STATUS_REASONS.get(response.status_code, f"X returned HTTP {response.status_code}."), 502)
        try:
            return response.json()
        except ValueError as error:
            raise AnalyticsError("X returned an unreadable answer.", 502) from error

    def summary(self, session: Session) -> AnalyticsSummaryResponse:
        posts = self._live_posts(session)
        latest: dict[str, PostMetricRecord] = {}
        if posts:
            ids = [p.external_id for p in posts if p.external_id]
            for row in session.scalars(
                select(PostMetricRecord).where(PostMetricRecord.post_id.in_(ids)).order_by(PostMetricRecord.captured_on)
            ).all():
                latest[row.post_id] = row  # ascending by date, so the last one wins
        items: list[AnalyticsPostItem] = []
        for post in posts:
            m = latest.get(post.external_id or "")
            engagements = (m.likes + m.replies + m.reposts + m.quotes) if m else 0
            impressions = m.impressions if m else 0
            items.append(
                AnalyticsPostItem(
                    post_id=post.external_id or "",
                    text=post.text,
                    posted_at=_aware(post.created_at).isoformat(),
                    impressions=impressions,
                    likes=m.likes if m else 0,
                    replies=m.replies if m else 0,
                    reposts=m.reposts if m else 0,
                    quotes=m.quotes if m else 0,
                    bookmarks=m.bookmarks if m else 0,
                    engagements=engagements,
                    engagement_rate=round(engagements / impressions, 4) if impressions > 0 else None,
                    has_numbers=m is not None,
                )
            )
        total_impressions = sum(i.impressions for i in items)
        total_engagements = sum(i.engagements for i in items)
        ranked = [i for i in items if i.engagements > 0]
        top = max(ranked, key=lambda i: i.engagements).post_id if ranked else None
        refreshed = max((_aware(r.captured_at) for r in latest.values()), default=None)
        mentions = session.scalar(select(func.count()).select_from(MentionRecord)) or 0
        replies = session.scalar(select(func.count()).select_from(MentionRecord).where(MentionRecord.status == "replied")) or 0
        return AnalyticsSummaryResponse(
            totals=AnalyticsTotals(
                posts=len(items),
                impressions=total_impressions,
                engagements=total_engagements,
                engagement_rate=round(total_engagements / total_impressions, 4) if total_impressions > 0 else None,
                mentions_received=int(mentions),
                replies_sent=int(replies),
            ),
            items=items,
            top_post_id=top,
            last_refreshed=refreshed.isoformat() if refreshed else None,
        )
