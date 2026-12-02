"""Publishing pipeline for scheduled X posts.

Only a dry-run poster exists today: it records what *would* be posted and never
contacts X. A live poster is added later behind the same `SocialPoster` interface.

Safety rules applied to every scheduled entry before anything is posted:
* only entries that came from a saved draft (never demo calendar rows),
* the draft must still be approved (editing an approved draft resets it),
* the text must pass the unsupported-investment-claim filter,
* the text must fit X's 280-character limit,
* a global pause switch stops all publishing instantly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db_models import AppSettingRecord, CalendarRecord, DraftRecord, PublishLogRecord
from app.models import PublishLogItem, PublishRunResponse, PublishStatusResponse, _reject_unsupported_claims

MAX_X_LENGTH = 280
PAUSE_KEY = "publishing_paused"
DEFAULT_RUN_LIMIT = 20
LIVE_UNAVAILABLE_NOTE = "Dry run: nothing is posted to X. Live posting is not available yet."


class LivePublishingUnavailable(Exception):
    """Raised when X_PUBLISH_MODE asks for live posting before it exists."""


@dataclass(frozen=True)
class PostResult:
    external_id: str


class SocialPoster(Protocol):
    mode: str

    def post(self, text: str) -> PostResult: ...


class DryRunPoster:
    """Pretends to post. Never touches the network."""

    mode = "dry_run"

    def post(self, text: str) -> PostResult:
        return PostResult(external_id=f"dry-run-{uuid4().hex[:10]}")


def configured_mode() -> str:
    return (os.getenv("X_PUBLISH_MODE") or "dry_run").strip().lower()


def get_poster() -> SocialPoster:
    mode = configured_mode()
    if mode == "dry_run":
        return DryRunPoster()
    # Real posting needs OAuth, token storage and an X client, none of which exist yet.
    raise LivePublishingUnavailable(mode)


def build_post_text(caption: str, hashtags: list[str]) -> str:
    """Caption plus as many hashtags as fit within the X limit (caption is never cut)."""
    text = caption.strip()
    for tag in hashtags:
        candidate = f"{text}\n\n{tag}" if "\n\n" not in text else f"{text} {tag}"
        if len(candidate) > MAX_X_LENGTH:
            break
        text = candidate
    return text


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _to_item(record: PublishLogRecord) -> PublishLogItem:
    return PublishLogItem(
        id=record.id,
        calendar_entry_id=record.calendar_entry_id,
        draft_id=record.draft_id,
        mode=record.mode,
        status=record.status,
        text=record.text,
        external_id=record.external_id,
        reason=record.reason,
        created_at=_aware(record.created_at).isoformat(),
    )


class PublishService:
    def __init__(self, poster: SocialPoster | None = None) -> None:
        self._poster = poster

    # -- switches ---------------------------------------------------------
    def is_paused(self, session: Session) -> bool:
        record = session.get(AppSettingRecord, PAUSE_KEY)
        return record is not None and record.value == "1"

    def set_paused(self, session: Session, paused: bool) -> None:
        with session.begin():
            record = session.get(AppSettingRecord, PAUSE_KEY)
            if record is None:
                session.add(AppSettingRecord(key=PAUSE_KEY, value="1" if paused else "0"))
            else:
                record.value = "1" if paused else "0"

    # -- queries ----------------------------------------------------------
    def _due_entries(self, session: Session, now: datetime, done: set[str]) -> list[CalendarRecord]:
        """X entries from drafts whose time has come and that are not yet done."""
        candidates = session.scalars(
            select(CalendarRecord)
            .where(CalendarRecord.channel == "X", CalendarRecord.draft_id.is_not(None))
            .order_by(CalendarRecord.scheduled_for.asc(), CalendarRecord.id)
        ).all()
        due = [entry for entry in candidates if _aware(entry.scheduled_for) <= now]
        if not due:
            return []
        finished = set(
            session.scalars(
                select(PublishLogRecord.calendar_entry_id).where(
                    PublishLogRecord.calendar_entry_id.in_([entry.id for entry in due]),
                    PublishLogRecord.status.in_(done),
                )
            ).all()
        )
        return [entry for entry in due if entry.id not in finished]

    def status(self, session: Session, now: datetime | None = None) -> PublishStatusResponse:
        moment = now or datetime.now(timezone.utc)
        mode = configured_mode()
        with session.begin():
            paused = self.is_paused(session)
            ready = attention = 0
            if mode == "dry_run":
                for entry in self._due_entries(session, moment, {"published", "dry_run"}):
                    if self._evaluate(session, entry)[1] is None:
                        ready += 1
                    else:
                        attention += 1
        return PublishStatusResponse(
            mode=mode,
            paused=paused,
            due_count=ready,
            attention_count=attention,
            live_available=False,
            note=LIVE_UNAVAILABLE_NOTE if mode == "dry_run" else "X_PUBLISH_MODE is set to live, which is not available yet; nothing will be posted.",
        )

    def log(self, session: Session, limit: int = 50) -> list[PublishLogItem]:
        with session.begin():
            records = session.scalars(
                select(PublishLogRecord).order_by(PublishLogRecord.created_at.desc(), PublishLogRecord.id).limit(limit)
            ).all()
            return [_to_item(record) for record in records]

    # -- the run ----------------------------------------------------------
    def run_due(self, session: Session, now: datetime | None = None, limit: int = DEFAULT_RUN_LIMIT) -> PublishRunResponse:
        moment = now or datetime.now(timezone.utc)
        poster = self._poster or get_poster()  # raises LivePublishingUnavailable for live mode
        # A dry run is a rehearsal: it must not stop a later live run from posting the entry.
        done = {"published", "dry_run"} if poster.mode == "dry_run" else {"published"}
        items: list[PublishLogItem] = []
        with session.begin():
            if self.is_paused(session):
                return PublishRunResponse(mode=poster.mode, paused=True, processed=0, items=[])
            for entry in self._due_entries(session, moment, done)[:limit]:
                record = self._process(session, entry, poster, moment)
                if record is not None:
                    items.append(_to_item(record))
        return PublishRunResponse(mode=poster.mode, paused=False, processed=len(items), items=items)

    def _evaluate(self, session: Session, entry: CalendarRecord) -> tuple[str, str | None]:
        """Return (text, blocking reason). A reason of None means the entry is safe to post."""
        draft = session.get(DraftRecord, entry.draft_id) if entry.draft_id else None
        # Always report the draft's *current* text, not the snapshot taken when it was scheduled.
        text = build_post_text(draft.caption, list(draft.hashtags)) if draft is not None else entry.body
        if draft is None:
            return text, "The draft for this entry no longer exists."
        if draft.status != "approved":
            return text, "The draft is not approved. Edit-and-approve it again before it can post."
        if draft.platform != "x":
            return text, "The draft is not an X draft."
        try:
            _reject_unsupported_claims(text, "post")
        except ValueError:
            return text, "The text contains guaranteed-return or unsupported investment claims."
        if len(text) > MAX_X_LENGTH:
            return text, f"The text is {len(text)} characters; X allows {MAX_X_LENGTH}."
        return text, None

    def _process(self, session: Session, entry: CalendarRecord, poster: SocialPoster, now: datetime) -> PublishLogRecord | None:
        text, reason = self._evaluate(session, entry)

        if reason is not None:
            # Do not repeat an identical blocked row on every run.
            latest = session.scalar(
                select(PublishLogRecord)
                .where(PublishLogRecord.calendar_entry_id == entry.id)
                .order_by(PublishLogRecord.created_at.desc(), PublishLogRecord.id)
                .limit(1)
            )
            if latest is not None and latest.status == "blocked" and latest.reason == reason:
                return None
            return self._record(session, entry, poster.mode, "blocked", text, reason=reason, now=now)

        try:
            result = poster.post(text)
        except Exception as error:  # the log keeps the type only, never provider text or secrets
            return self._record(session, entry, poster.mode, "failed", text, reason=f"Posting failed ({type(error).__name__}).", now=now)
        status = "dry_run" if poster.mode == "dry_run" else "published"
        return self._record(session, entry, poster.mode, status, text, external_id=result.external_id, now=now)

    @staticmethod
    def _record(
        session: Session,
        entry: CalendarRecord,
        mode: str,
        status: str,
        text: str,
        *,
        now: datetime,
        reason: str | None = None,
        external_id: str | None = None,
    ) -> PublishLogRecord:
        record = PublishLogRecord(
            id=str(uuid4()),
            calendar_entry_id=entry.id,
            draft_id=entry.draft_id,
            brand_id=entry.brand_id,
            platform="x",
            mode=mode,
            status=status,
            text=text,
            external_id=external_id,
            reason=reason,
            created_at=now,
        )
        session.add(record)
        return record
