"""Validated request and response schemas for the demonstration API."""

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HealthResponse(StrictModel):
    status: str
    mode: str


class Metric(StrictModel):
    label: str
    value: str
    change: str
    is_demo: bool = True


class OverviewResponse(StrictModel):
    brand_id: str
    brand_name: str
    period: str
    metrics: list[Metric]
    is_demo: bool = True


class ActivityItem(StrictModel):
    id: str
    kind: Literal["campaign", "draft", "calendar"]
    title: str
    detail: str
    occurred_at: str
    is_demo: bool = True


class ActivityListResponse(StrictModel):
    items: list[ActivityItem]
    total: int = Field(ge=0)
    is_demo: bool = True


class Campaign(StrictModel):
    id: str
    brand_id: str
    name: str
    channel: str
    status: str
    progress: int = Field(ge=0, le=100)
    target_date: str
    is_demo: bool = True


class CampaignListResponse(StrictModel):
    items: list[Campaign]
    total: int = Field(ge=0)
    is_demo: bool = True


CampaignChannel = Literal["Instagram", "LinkedIn", "X", "Facebook", "Email"]
CampaignObjective = Literal["awareness", "education", "consideration", "engagement"]


class CampaignCreateRequest(StrictModel):
    name: str = Field(min_length=3, max_length=80)
    channel: CampaignChannel
    objective: CampaignObjective
    target_date: date

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("campaign name must contain at least 3 non-whitespace characters")
        if len(cleaned) > 80:
            raise ValueError("campaign name must contain at most 80 characters")
        return cleaned

    @field_validator("target_date")
    @classmethod
    def validate_target_date(cls, value: date) -> date:
        if value < date.today():
            raise ValueError("target_date cannot be in the past")
        return value


class CampaignUpdateRequest(StrictModel):
    name: str | None = Field(default=None, min_length=3, max_length=80)
    channel: CampaignChannel | None = None
    objective: CampaignObjective | None = None
    target_date: date | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("campaign name must contain at least 3 non-whitespace characters")
        return cleaned

    @field_validator("target_date")
    @classmethod
    def validate_target_date(cls, value: date | None) -> date | None:
        return value


class ContentItem(StrictModel):
    id: str
    brand_id: str
    channel: str
    title: str
    body: str
    status: str
    scheduled_for: str
    is_ai_generated_example: bool = True


class ContentListResponse(StrictModel):
    items: list[ContentItem]
    total: int = Field(ge=0)
    is_demo: bool = True


class CalendarEntry(ContentItem):
    draft_id: str | None = None


class CalendarListResponse(StrictModel):
    items: list[CalendarEntry]
    total: int = Field(ge=0)
    is_demo: bool = True


class ScheduleCreateRequest(StrictModel):
    draft_id: str = Field(min_length=1, max_length=36)
    scheduled_for: datetime

    @field_validator("scheduled_for")
    @classmethod
    def validate_scheduled_for(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("scheduled_for must include a timezone")
        if value <= datetime.now(value.tzinfo):
            raise ValueError("scheduled_for must be in the future")
        return value


class ScheduleUpdateRequest(StrictModel):
    scheduled_for: datetime

    @field_validator("scheduled_for")
    @classmethod
    def validate_scheduled_for(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("scheduled_for must include a timezone")
        if value <= datetime.now(value.tzinfo):
            raise ValueError("scheduled_for must be in the future")
        return value


Platform = Literal["x", "linkedin", "instagram", "facebook"]
Objective = Literal["brand_awareness", "engagement", "education", "product_promotion"]
Tone = Literal["professional", "inspiring", "friendly", "persuasive"]
DraftStatus = Literal["draft", "approved"]


class ContentGenerationRequest(StrictModel):
    topic: str = Field(min_length=3, max_length=160)
    platform: Platform
    objective: Objective
    tone: Tone
    keywords: str | None = Field(default=None, max_length=240)

    @field_validator("topic")
    @classmethod
    def normalize_topic(cls, value: str) -> str:
        return _normalize_marketing_input(value, "topic")

    @field_validator("keywords")
    @classmethod
    def normalize_keywords(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_marketing_input(value, "keywords", allow_empty=True)


class GeneratedContent(StrictModel):
    topic: str
    caption: str = Field(min_length=1, max_length=2800)
    hashtags: list[str] = Field(max_length=8)
    platform: Platform
    objective: Objective
    tone: Tone
    character_count: int = Field(ge=0)
    is_demo_generated: bool = False

    @field_validator("caption")
    @classmethod
    def validate_caption(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("caption must not be blank")
        _reject_unsupported_claims(cleaned, "caption")
        return cleaned

    @field_validator("hashtags")
    @classmethod
    def validate_hashtags(cls, values: list[str]) -> list[str]:
        return _normalize_hashtags(values)

    @model_validator(mode="after")
    def validate_character_count(self) -> "GeneratedContent":
        if self.character_count != len(self.caption):
            raise ValueError("character_count must match caption length")
        return self


class SaveDraftRequest(StrictModel):
    topic: str = Field(min_length=3, max_length=160)
    caption: str = Field(min_length=1, max_length=2800)
    hashtags: list[str] = Field(max_length=8)
    platform: Platform
    objective: Objective
    tone: Tone
    is_demo_generated: bool = True

    @field_validator("topic")
    @classmethod
    def normalize_topic(cls, value: str) -> str:
        return _normalize_marketing_input(value, "topic")

    @field_validator("caption")
    @classmethod
    def normalize_caption(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("caption must not be blank")
        _reject_unsupported_claims(cleaned, "caption")
        return cleaned

    @field_validator("hashtags")
    @classmethod
    def validate_hashtags(cls, values: list[str]) -> list[str]:
        return _normalize_hashtags(values)


class DraftUpdateRequest(StrictModel):
    caption: str | None = Field(default=None, min_length=1, max_length=2800)
    hashtags: list[str] | None = Field(default=None, max_length=8)
    status: DraftStatus | None = None

    @field_validator("caption")
    @classmethod
    def normalize_caption(cls, value: str | None) -> str | None:
        if value is None:
            return value
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("caption must not be blank")
        _reject_unsupported_claims(cleaned, "caption")
        return cleaned

    @field_validator("hashtags")
    @classmethod
    def validate_hashtags(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return values
        return _normalize_hashtags(values)


class DraftResponse(StrictModel):
    id: str
    brand_id: str = "fundly"
    topic: str
    caption: str
    hashtags: list[str]
    platform: Platform
    objective: Objective
    tone: Tone
    character_count: int = Field(ge=0)
    status: DraftStatus
    created_at: str
    updated_at: str
    is_demo_generated: bool = True


class DraftListResponse(StrictModel):
    items: list[DraftResponse]
    total: int = Field(ge=0)
    is_demo: bool = True


PublishStatus = Literal["dry_run", "published", "failed", "blocked"]


class PublishLogItem(StrictModel):
    id: str
    calendar_entry_id: str
    draft_id: str | None = None
    mode: str
    status: PublishStatus
    text: str
    external_id: str | None = None
    reason: str | None = None
    created_at: str


class PublishLogResponse(StrictModel):
    items: list[PublishLogItem]
    total: int = Field(ge=0)


class PublishStatusResponse(StrictModel):
    mode: str
    paused: bool
    due_count: int = Field(ge=0)
    attention_count: int = Field(default=0, ge=0)
    live_available: bool = False
    live_armed: bool = False
    note: str


class PublishScheduleResponse(StrictModel):
    """When the next scheduled X posts are due, so a scheduler can stay asleep until then."""

    will_run: bool
    due_times: list[str]


class PublishRunResponse(StrictModel):
    mode: str
    paused: bool
    processed: int = Field(ge=0)
    items: list[PublishLogItem]


PosterTemplate = Literal["quote", "tip", "feature", "announcement"]
PosterFormat = Literal["landscape", "square"]
PosterTheme = Literal["violet", "midnight", "sunrise"]


class PosterRenderRequest(StrictModel):
    template: PosterTemplate = "quote"
    format: PosterFormat = "landscape"
    theme: PosterTheme = "violet"
    headline: str = Field(min_length=3, max_length=140)
    body: str | None = Field(default=None, max_length=220)
    cta: str | None = Field(default=None, max_length=32)

    @field_validator("headline")
    @classmethod
    def normalize_headline(cls, value: str) -> str:
        return _normalize_marketing_input(value, "headline")

    @field_validator("body", "cta")
    @classmethod
    def normalize_optional_text(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        cleaned = _normalize_marketing_input(value, info.field_name, allow_empty=True)
        return cleaned or None


class PosterResponse(StrictModel):
    template: PosterTemplate
    format: PosterFormat
    theme: PosterTheme
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    svg: str
    alt_text: str
    disclaimer: str


def _normalize_marketing_input(value: str, field_name: str, allow_empty: bool = False) -> str:
    cleaned = " ".join(value.split())
    if not cleaned and not allow_empty:
        raise ValueError(f"{field_name} must not be blank")
    if field_name == "topic" and len(cleaned) < 3:
        raise ValueError("topic must contain at least 3 non-whitespace characters")
    if cleaned:
        _reject_unsupported_claims(cleaned, field_name)
    return cleaned


def _reject_unsupported_claims(value: str, field_name: str) -> None:
    unsupported_claim = re.compile(
        r"\b(?:guarantee(?:d)?\s+(?:returns?|profits?|income|wealth|growth|success|results?)|"
        r"risk[- ]free|no[- ]risk|zero[- ]risk|double\s+your\s+money|beat\s+the\s+market|"
        r"(?:can't|cannot|never)\s+lose|get\s+rich(?:\s+quick)?|easy\s+money|instant\s+wealth|"
        r"100%\s+(?:return|profit))\b",
        re.IGNORECASE,
    )
    compact_claim = re.compile(
        r"#?(?:guarantee(?:d)?(?:returns?|profits?|income|wealth|growth|success|results?)|"
        r"riskfree|norisk|zerorisk|doubleyourmoney|beatmarket|cantlose|cannotlose|neverlose|"
        r"getrich(?:quick)?|easymoney|instantwealth)",
        re.IGNORECASE,
    )
    unsupported_performance_figure = re.compile(
        r"\b(?:"
        r"\d+(?:\.\d+)?\s*%\s*(?:(?:annual(?:ized)?|yearly|monthly)\s+)?"
        r"(?:returns?|profits?|gains?|growth|performance)|"
        r"(?:returns?|profits?|gains?|growth|performance)\s+(?:of\s+)?\d+(?:\.\d+)?\s*%|"
        r"(?:returned|grew|increased|gained)\s+(?:by\s+)?\d+(?:\.\d+)?\s*%|"
        r"(?:returned|earned|generated|delivered)\s+\d+(?:\.\d+)?\s*%\s+(?:returns?|profits?|gains?)|"
        r"(?:returned|earned|generated|delivered)\s+\$\s*\d[\d,]*(?:\.\d{1,2})?"
        r")(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )
    if (
        unsupported_claim.search(value)
        or compact_claim.search(value.replace(" ", ""))
        or unsupported_performance_figure.search(value)
    ):
        raise ValueError(f"Remove guaranteed-return or unsupported investment claims from {field_name}")


def _normalize_hashtags(values: list[str]) -> list[str]:
    normalized: list[str] = []
    for value in values:
        tag = value.strip()
        if not re.fullmatch(r"#[A-Za-z0-9_]{1,40}", tag):
            raise ValueError("hashtags must start with # and contain only letters, numbers, or underscores")
        _reject_unsupported_claims(tag, "hashtags")
        normalized.append(tag)
    return normalized


class XConnectionStatus(StrictModel):
    configured: bool
    connected: bool
    needs_reconnect: bool
    username: str | None = None
    scopes: list[str] = Field(default_factory=list)
    connected_at: datetime | None = None


class XConnectStartResponse(StrictModel):
    authorize_url: str


class PublishNowRequest(StrictModel):
    calendar_entry_id: str = Field(min_length=1, max_length=36)
    confirm: Literal[True]


class PublishReadyItem(StrictModel):
    calendar_entry_id: str
    draft_id: str
    text: str
    scheduled_for: str
    has_image: bool = False


class PublishReadyResponse(StrictModel):
    items: list[PublishReadyItem]


class DraftImageUpload(StrictModel):
    data_base64: str = Field(min_length=8, max_length=8_000_000)
    alt_text: str = Field(default="", max_length=1000)


class DraftImageInfo(StrictModel):
    has_image: bool
    content_type: str | None = None
    size_bytes: int = 0
    alt_text: str = ""


MentionStatus = Literal["new", "replied", "skipped", "failed"]


class MentionItem(StrictModel):
    id: str
    author_username: str
    author_name: str
    text: str
    posted_at: str
    status: MentionStatus
    draft_reply: str | None = None
    reason: str | None = None
    reply_external_id: str | None = None


class MentionListResponse(StrictModel):
    items: list[MentionItem]


class MentionCheckResponse(StrictModel):
    fetched: int = Field(ge=0)
    new: int = Field(ge=0)
    message: str


class MentionDraftUpdate(StrictModel):
    draft_reply: str = Field(min_length=1, max_length=1000)


class MentionSendRequest(StrictModel):
    text: str = Field(min_length=1, max_length=1000)
    confirm: Literal[True]


class MentionSendResponse(StrictModel):
    item: MentionItem
    sent: bool
    message: str


class AnalyticsPostItem(StrictModel):
    post_id: str
    text: str
    posted_at: str
    impressions: int = Field(ge=0)
    likes: int = Field(ge=0)
    replies: int = Field(ge=0)
    reposts: int = Field(ge=0)
    quotes: int = Field(ge=0)
    bookmarks: int = Field(ge=0)
    engagements: int = Field(ge=0)
    engagement_rate: float | None = None
    has_numbers: bool


class AnalyticsTotals(StrictModel):
    posts: int = Field(ge=0)
    impressions: int = Field(ge=0)
    engagements: int = Field(ge=0)
    engagement_rate: float | None = None
    mentions_received: int = Field(ge=0)
    replies_sent: int = Field(ge=0)


class AnalyticsSummaryResponse(StrictModel):
    totals: AnalyticsTotals
    items: list[AnalyticsPostItem]
    top_post_id: str | None = None
    last_refreshed: str | None = None


class AnalyticsRefreshResponse(StrictModel):
    updated: int = Field(ge=0)
    missing: int = Field(ge=0)
    message: str


class FundlySourceStatus(StrictModel):
    enabled: bool
    facts: int
    skipped: int
    error: str
    refreshed_at: float | None = None


class FundlyFactItem(StrictModel):
    section: str
    text: str


class FundlyKnowledgeStatus(StrictModel):
    file: FundlySourceStatus
    saved: FundlySourceStatus
    api: FundlySourceStatus
    file_path: str
    total_facts: int
    facts: list[FundlyFactItem]


class SiteScanRequest(StrictModel):
    url: str = Field(min_length=8, max_length=300)


class SiteScanResponse(StrictModel):
    url: str
    title: str
    page_chars: int = Field(ge=0)
    proposals: list[str]


class SiteFactsSaveRequest(StrictModel):
    url: str = Field(min_length=8, max_length=300)
    facts: list[str] = Field(min_length=1, max_length=12)


class SavedSiteFact(StrictModel):
    id: str
    text: str
    source_url: str
    created_at: str


class SavedSiteFactsResponse(StrictModel):
    items: list[SavedSiteFact]
    total: int = Field(ge=0)
    skipped: int = Field(default=0, ge=0)


class LinkTrackingStatus(StrictModel):
    enabled: bool
    domains: list[str]
    example_before: str
    example_after: str
    note: str


class LinkTrackingUpdate(StrictModel):
    enabled: bool
