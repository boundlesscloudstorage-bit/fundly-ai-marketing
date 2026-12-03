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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services import link_tracking
from app.db_models import AppSettingRecord, CalendarRecord, DraftImageRecord, DraftRecord, PublishLogRecord
from app.models import PublishLogItem, PublishReadyItem, PublishReadyResponse, PublishRunResponse, PublishScheduleResponse, PublishStatusResponse, _reject_unsupported_claims

MAX_X_LENGTH = 280
PAUSE_KEY = "publishing_paused"
DEFAULT_RUN_LIMIT = 20
LIVE_UNAVAILABLE_NOTE = "Dry run: nothing is posted to X."
ARMED_KEY = "live_scheduled_armed"


class LivePublishingUnavailable(Exception):
    """Raised when X_PUBLISH_MODE asks for live posting but no live poster is set up."""


class LiveNotArmed(Exception):
    """Scheduled live posting is off until it is armed in the app."""


class PublishBlocked(Exception):
    """A manual publish was refused; the message is safe to show."""


class PostRejected(Exception):
    """The poster failed; `reason` is a short, secret-free explanation for the log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class PostResult:
    external_id: str


@dataclass(frozen=True)
class PostImage:
    data: bytes = field(repr=False)
    content_type: str
    alt_text: str = ""


class SocialPoster(Protocol):
    mode: str

    def post(self, text: str) -> PostResult: ...  # posters that support images also accept `image=PostImage`


class DryRunPoster:
    """Pretends to post. Never touches the network."""

    mode = "dry_run"

    def post(self, text: str, image: PostImage | None = None) -> PostResult:
        return PostResult(external_id=f"dry-run-{uuid4().hex[:10]}")


def configured_mode() -> str:
    return (os.getenv("X_PUBLISH_MODE") or "dry_run").strip().lower()


def get_poster(live_factory=None) -> SocialPoster:
    mode = configured_mode()
    if mode == "dry_run":
        return DryRunPoster()
    if mode == "live" and live_factory is not None:
        return live_factory()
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
    def __init__(self, poster: SocialPoster | None = None, live_poster_factory=None) -> None:
        self._poster = poster
        self._live_factory = live_poster_factory

    def _resolve_poster(self) -> tuple[SocialPoster, bool]:
        """Return (poster, gated). Gated posters (real X) need scheduled posting armed."""
        if self._poster is not None:
            return self._poster, False
        poster = get_poster(self._live_factory)
        return poster, poster.mode == "live"

    def is_armed(self, session: Session) -> bool:
        record = session.get(AppSettingRecord, ARMED_KEY)
        return record is not None and record.value == "1"

    def set_armed(self, session: Session, armed: bool) -> PublishStatusResponse:
        """Turn scheduled live posting on or off. Arming needs one successful manual live post first."""
        with session.begin():
            if armed:
                if configured_mode() != "live":
                    raise PublishBlocked("Set X_PUBLISH_MODE=live in api/.env and restart the API first.")
                first = session.scalar(
                    select(PublishLogRecord.id).where(PublishLogRecord.mode == "live", PublishLogRecord.status == "published").limit(1)
                )
                if first is None:
                    raise PublishBlocked("Publish one post by hand with Post now before allowing scheduled posting.")
            record = session.get(AppSettingRecord, ARMED_KEY)
            if record is None:
                session.add(AppSettingRecord(key=ARMED_KEY, value="1" if armed else "0"))
            else:
                record.value = "1" if armed else "0"
        return self.status(session)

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
        live_ready = mode == "live" and self._live_factory is not None
        with session.begin():
            paused = self.is_paused(session)
            armed = self.is_armed(session)
            ready = attention = 0
            if mode == "dry_run" or live_ready:
                done = {"published", "dry_run"} if mode == "dry_run" else {"published", "failed"}
                for entry in self._due_entries(session, moment, done):
                    if self._evaluate(session, entry)[1] is None:
                        ready += 1
                    else:
                        attention += 1
        if mode == "dry_run":
            note = LIVE_UNAVAILABLE_NOTE
        elif not live_ready:
            note = "X_PUBLISH_MODE is set to live, but live posting is not set up; nothing will be posted."
        elif armed:
            note = "LIVE: due posts are published to X automatically. Pause stops everything."
        else:
            note = "LIVE, scheduled posting is OFF. Posts go out only when you use Post now."
        return PublishStatusResponse(
            mode=mode,
            paused=paused,
            due_count=ready,
            attention_count=attention,
            live_available=live_ready,
            live_armed=armed,
            note=note,
        )

    def schedule(self, session: Session, now: datetime | None = None, limit: int = 50) -> PublishScheduleResponse:
        """Due times of X posts a scheduled run would act on, oldest first.

        Empty (and will_run False) when nothing could be sent: paused, live but not armed, or live
        posting not set up. Posts that need attention are left out so they never cause a wake-up.
        """
        moment = now or datetime.now(timezone.utc)
        mode = configured_mode()
        live_ready = mode == "live" and self._live_factory is not None
        with session.begin():
            if self.is_paused(session):
                return PublishScheduleResponse(will_run=False, due_times=[])
            if mode == "live" and not (live_ready and self.is_armed(session)):
                return PublishScheduleResponse(will_run=False, due_times=[])
            done = {"published", "dry_run"} if mode == "dry_run" else {"published", "failed"}
            candidates = session.scalars(
                select(CalendarRecord)
                .where(CalendarRecord.channel == "X", CalendarRecord.draft_id.is_not(None))
                .order_by(CalendarRecord.scheduled_for.asc(), CalendarRecord.id)
            ).all()
            finished = set(
                session.scalars(
                    select(PublishLogRecord.calendar_entry_id).where(
                        PublishLogRecord.calendar_entry_id.in_([entry.id for entry in candidates]),
                        PublishLogRecord.status.in_(done),
                    )
                ).all()
            ) if candidates else set()
            times: list[str] = []
            for entry in candidates:
                if entry.id in finished or self._evaluate(session, entry)[1] is not None:
                    continue
                times.append(_aware(entry.scheduled_for).isoformat())
                if len(times) >= limit:
                    break
        return PublishScheduleResponse(will_run=bool(times), due_times=times)

    def ready(self, session: Session, limit: int = 20) -> PublishReadyResponse:
        """Scheduled X entries that could be posted by hand right now (due or not), oldest first."""
        with session.begin():
            candidates = session.scalars(
                select(CalendarRecord)
                .where(CalendarRecord.channel == "X", CalendarRecord.draft_id.is_not(None))
                .order_by(CalendarRecord.scheduled_for.asc(), CalendarRecord.id)
            ).all()
            posted = set(
                session.scalars(
                    select(PublishLogRecord.calendar_entry_id).where(
                        PublishLogRecord.mode == "live", PublishLogRecord.status == "published"
                    )
                ).all()
            )
            with_image = set(session.scalars(select(DraftImageRecord.draft_id)).all())
            items: list[PublishReadyItem] = []
            for entry in candidates:
                if entry.id in posted:
                    continue
                text, reason = self._evaluate(session, entry)
                if reason is None:
                    items.append(
                        PublishReadyItem(
                            calendar_entry_id=entry.id,
                            draft_id=entry.draft_id,
                            text=text,
                            scheduled_for=_aware(entry.scheduled_for).isoformat(),
                            has_image=entry.draft_id in with_image,
                        )
                    )
                if len(items) >= limit:
                    break
        return PublishReadyResponse(items=items)

    def log(self, session: Session, limit: int = 50) -> list[PublishLogItem]:
        with session.begin():
            records = session.scalars(
                select(PublishLogRecord).order_by(PublishLogRecord.created_at.desc(), PublishLogRecord.id).limit(limit)
            ).all()
            return [_to_item(record) for record in records]

    # -- the run ----------------------------------------------------------
    def run_due(self, session: Session, now: datetime | None = None, limit: int = DEFAULT_RUN_LIMIT) -> PublishRunResponse:
        moment = now or datetime.now(timezone.utc)
        poster, gated = self._resolve_poster()  # raises LivePublishingUnavailable for live mode without a poster
        # A dry run is a rehearsal: it must not stop a later live run from posting the entry.
        # A failed live post is not retried automatically (it may have reached X); use Post now.
        done = {"published", "dry_run"} if poster.mode == "dry_run" else {"published", "failed"} if gated else {"published"}
        items: list[PublishLogItem] = []
        with session.begin():
            if self.is_paused(session):
                return PublishRunResponse(mode=poster.mode, paused=True, processed=0, items=[])
            if gated and not self.is_armed(session):
                raise LiveNotArmed()
            for entry in self._due_entries(session, moment, done)[:limit]:
                record = self._process(session, entry, poster, moment)
                if record is not None:
                    items.append(_to_item(record))
        return PublishRunResponse(mode=poster.mode, paused=False, processed=len(items), items=items)

    def post_now(self, session: Session, entry_id: str, now: datetime | None = None) -> PublishLogItem:
        """Publish one entry by hand. The explicit action is the approval; it ignores the schedule."""
        moment = now or datetime.now(timezone.utc)
        poster, _gated = self._resolve_poster()
        with session.begin():
            if self.is_paused(session):
                raise PublishBlocked("Publishing is paused. Resume it first.")
            entry = session.get(CalendarRecord, entry_id)
            if entry is None or entry.channel != "X" or entry.draft_id is None:
                raise PublishBlocked("Only scheduled X posts made from a saved draft can be posted.")
            already = session.scalar(
                select(PublishLogRecord.id).where(
                    PublishLogRecord.calendar_entry_id == entry.id, PublishLogRecord.status == "published"
                ).limit(1)
            )
            if already is not None:
                raise PublishBlocked("This entry was already posted to X.")
            _text, reason = self._evaluate(session, entry)
            if reason is not None:
                raise PublishBlocked(reason)
            record = self._process(session, entry, poster, moment)
            return _to_item(record)

    @staticmethod
    def _load_image(session: Session, draft_id: str | None) -> PostImage | None:
        row = session.get(DraftImageRecord, draft_id) if draft_id else None
        return None if row is None else PostImage(data=row.data, content_type=row.content_type, alt_text=row.alt_text)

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
        # Tag after the length check: X counts every link as a fixed length, so UTM text costs no characters.
        if link_tracking.is_enabled(session):
            text = link_tracking.tag_links(text, draft.topic, draft.id)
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

        image = self._load_image(session, entry.draft_id)
        try:
            result = poster.post(text, image=image) if image is not None else poster.post(text)
        except PostRejected as error:
            return self._record(session, entry, poster.mode, "failed", text, reason=error.reason[:240], now=now)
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
