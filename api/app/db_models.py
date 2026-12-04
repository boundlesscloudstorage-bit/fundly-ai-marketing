"""SQLAlchemy persistence models."""

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Index, Integer, JSON, LargeBinary, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DraftRecord(Base):
    __tablename__ = "drafts"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'approved')", name="ck_drafts_status"),
        CheckConstraint(
            "platform IN ('x', 'linkedin', 'instagram', 'facebook')",
            name="ck_drafts_platform",
        ),
        CheckConstraint("character_count >= 0", name="ck_drafts_character_count"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    brand_id: Mapped[str] = mapped_column(String(80), nullable=False, default="fundly", index=True)
    topic: Mapped[str] = mapped_column(String(160), nullable=False)
    caption: Mapped[str] = mapped_column(Text, nullable=False)
    hashtags: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    objective: Mapped[str] = mapped_column(String(40), nullable=False)
    tone: Mapped[str] = mapped_column(String(30), nullable=False)
    character_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    is_demo_generated: Mapped[bool] = mapped_column(nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class CampaignRecord(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint(
            "channel IN ('Instagram', 'LinkedIn', 'X', 'Facebook', 'Email')",
            name="ck_campaigns_channel",
        ),
        CheckConstraint(
            "status IN ('Planning', 'In progress')",
            name="ck_campaigns_status",
        ),
        CheckConstraint("progress >= 0 AND progress <= 100", name="ck_campaigns_progress"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    brand_id: Mapped[str] = mapped_column(String(80), nullable=False, default="fundly", index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    objective: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Planning", index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target_date: Mapped[str] = mapped_column(String(10), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class CalendarRecord(Base):
    __tablename__ = "calendar_entries"
    __table_args__ = (
        CheckConstraint("status = 'Scheduled'", name="ck_calendar_entries_status"),
        Index("uq_calendar_entries_draft_id", "draft_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    brand_id: Mapped[str] = mapped_column(String(80), nullable=False, default="fundly", index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Scheduled")
    scheduled_for: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AppSettingRecord(Base):
    """Small key/value store for runtime switches such as the publishing pause."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), nullable=False)


class PublishLogRecord(Base):
    """Audit trail of every publish attempt (dry run, live, failed or blocked)."""

    __tablename__ = "publish_log"
    __table_args__ = (
        CheckConstraint("status IN ('dry_run', 'published', 'failed', 'blocked')", name="ck_publish_log_status"),
        # A calendar entry can be marked published at most once, even if two workers race.
        Index(
            "uq_publish_log_entry_published",
            "calendar_entry_id",
            unique=True,
            sqlite_where=text("status = 'published'"),
            postgresql_where=text("status = 'published'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    calendar_entry_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    brand_id: Mapped[str] = mapped_column(String(80), nullable=False, default="fundly", index=True)
    platform: Mapped[str] = mapped_column(String(20), nullable=False, default="x")
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class XConnectionRecord(Base):
    """The connected X account for a brand. Tokens are stored encrypted, never in plain text."""

    __tablename__ = "x_connections"

    brand_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    x_user_id: Mapped[str] = mapped_column(String(40), nullable=False)
    x_username: Mapped[str] = mapped_column(String(40), nullable=False)
    access_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    expires_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    needs_reconnect: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connected_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class XOAuthStateRecord(Base):
    """One-time sign-in attempt: the state value and PKCE verifier, deleted when used."""

    __tablename__ = "x_oauth_states"

    state: Mapped[str] = mapped_column(String(100), primary_key=True)
    brand_id: Mapped[str] = mapped_column(String(80), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class DraftImageRecord(Base):
    """The poster image attached to a draft (at most one), posted with it to X."""

    __tablename__ = "draft_images"
    __table_args__ = (CheckConstraint("content_type IN ('image/png', 'image/jpeg')", name="ck_draft_images_type"),)

    draft_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    content_type: Mapped[str] = mapped_column(String(20), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    alt_text: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class MentionRecord(Base):
    """A post that mentioned the brand's X account, waiting for a human decision about a reply."""

    __tablename__ = "mentions"
    __table_args__ = (
        CheckConstraint("status IN ('new', 'replied', 'skipped', 'failed')", name="ck_mentions_status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the X post id
    brand_id: Mapped[str] = mapped_column(String(80), nullable=False, default="fundly", index=True)
    author_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    author_username: Mapped[str] = mapped_column(String(40), nullable=False)
    author_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    posted_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    fetched_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="new", index=True)
    draft_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    reply_external_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class ReplyOptOutRecord(Base):
    """People who must never get an automated reply (they asked, or the operator blocked them)."""

    __tablename__ = "reply_optouts"

    author_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    author_username: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class PostMetricRecord(Base):
    """One day's metric snapshot for a post we published (one row per post per day)."""

    __tablename__ = "post_metrics"

    post_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    captured_on: Mapped[object] = mapped_column(Date, primary_key=True)
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    replies: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reposts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quotes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bookmarks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    captured_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class SiteFactRecord(Base):
    """A fact learned from the website that a person read and approved. Used by the writer like the facts file."""

    __tablename__ = "fundly_site_facts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
