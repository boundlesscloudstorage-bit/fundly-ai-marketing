"""Local demo API for the Fundly AI Marketing Agent dashboard."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.database import SessionFactory, get_session
from app.db_models import CalendarRecord, CampaignRecord, DraftRecord, PublishLogRecord
from app.mock_data import CONTENT, OVERVIEW
from app.models import (
    Campaign,
    CampaignCreateRequest,
    CampaignListResponse,
    CampaignUpdateRequest,
    CalendarEntry,
    CalendarListResponse,
    ActivityItem,
    ActivityListResponse,
    ContentItem,
    ContentGenerationRequest,
    ContentListResponse,
    DraftListResponse,
    DraftResponse,
    DraftUpdateRequest,
    GeneratedContent,
    HealthResponse,
    OverviewResponse,
    PosterRenderRequest,
    PosterResponse,
    PublishLogResponse,
    PublishRunResponse,
    PublishStatusResponse,
    SaveDraftRequest,
    ScheduleCreateRequest,
    ScheduleUpdateRequest,
)
from app.services.campaign_repository import CampaignRepository
from app.services.calendar_repository import (
    CalendarDraftNotApproved,
    CalendarDraftNotFound,
    CalendarEntryAlreadyScheduled,
    CalendarEntryNotFound,
    CalendarRepository,
)
from app.services.content_generator import (
    AIConfigurationError,
    ContentGenerationError,
    AIAuthenticationError,
    AIInvalidResponseError,
    AIInvalidModelConfigurationError,
    AIModelUnavailableError,
    AIProviderConnectionError,
    AIProviderError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
    AIRequestRejectedError,
    AIRateLimitError,
    ContentGenerator,
)
from app.services.draft_repository import DraftInUse, DraftRepository, DraftVersionConflict
from app.services.poster_renderer import render_poster
from app.config import load_x_settings
from app.models import (
    AnalyticsRefreshResponse,
    AnalyticsSummaryResponse,
    FundlyFactItem,
    FundlyKnowledgeStatus,
    LinkTrackingStatus,
    LinkTrackingUpdate,
    FundlySourceStatus,
)
from app.access_control import install_access_control
from app.services import link_tracking
from app.services import site_facts
from app.services.fundly_knowledge import Fact, FundlyKnowledge
from app.services.site_reader import SiteReader, SiteReadError
from app.services.analytics import AnalyticsError, AnalyticsService
from app.services.mentions import MentionError, MentionsService
from app.services.draft_images import DraftImageService, ImageRejected
from app.models import (
    MentionCheckResponse,
    MentionDraftUpdate,
    MentionItem,
    MentionListResponse,
    MentionSendRequest,
    MentionSendResponse,
)
from app.models import DraftImageInfo, DraftImageUpload, PublishLogItem, PublishNowRequest, PublishReadyResponse, PublishScheduleResponse, SavedSiteFact, SavedSiteFactsResponse, SiteFactsSaveRequest, SiteScanRequest, SiteScanResponse, XConnectStartResponse, XConnectionStatus
from app.services.publisher import LiveNotArmed, LivePublishingUnavailable, PublishBlocked, PublishService
from app.services.x_poster import build_live_poster_factory
from app.services.x_connection import XConnectionError, XConnectionService

logger = logging.getLogger(__name__)
router = APIRouter()


def current_period(now: datetime | None = None) -> str:
    """Label the dashboard period with the current month, e.g. 'December 2026'."""
    moment = now or datetime.now(timezone.utc)
    return f"{moment.strftime('%B')} {moment.year}"


def _get_draft_repository(request: Request) -> DraftRepository:
    return request.app.state.draft_repository


def _get_campaign_repository(request: Request) -> CampaignRepository:
    return request.app.state.campaign_repository


def _get_calendar_repository(request: Request) -> CalendarRepository:
    return request.app.state.calendar_repository


def _get_publish_service(request: Request) -> PublishService:
    return request.app.state.publish_service


def _get_image_service(request: Request) -> DraftImageService:
    return request.app.state.image_service


def _get_analytics_service(request: Request) -> AnalyticsService:
    return request.app.state.analytics_service


def _get_mentions_service(request: Request) -> MentionsService:
    return request.app.state.mentions_service


def _get_x_service(request: Request) -> XConnectionService:
    return request.app.state.x_service


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    """Report that the local API process is ready."""
    return HealthResponse(status="ok", mode="demo")


@router.get(
    "/api/dashboard/overview",
    response_model=OverviewResponse,
    tags=["dashboard"],
    summary="Get dashboard metrics for the Fundly brand",
)
def get_overview(
    session: Session = Depends(get_session),
    campaign_repository: CampaignRepository = Depends(_get_campaign_repository),
    calendar_repository: CalendarRepository = Depends(_get_calendar_repository),
) -> OverviewResponse:
    """Return real counts from the workspace: campaigns, scheduled content, drafts waiting and posts published."""
    campaigns = campaign_repository.list(session)
    calendar_entries = calendar_repository.list(session)
    drafts_waiting = session.scalar(select(func.count()).select_from(DraftRecord).where(DraftRecord.status == "draft")) or 0
    published = session.scalar(
        select(func.count()).select_from(PublishLogRecord).where(PublishLogRecord.mode == "live", PublishLogRecord.status == "published")
    ) or 0
    overview = {
        "brand_id": OVERVIEW["brand_id"],
        "brand_name": OVERVIEW["brand_name"],
        "period": current_period(),
        "is_demo": False,
        "metrics": [
            {"label": "Active campaigns", "value": f"{len(campaigns):02d}", "change": "Planned and running", "is_demo": False},
            {"label": "Scheduled content", "value": str(len(calendar_entries)), "change": "On the content calendar", "is_demo": False},
            {"label": "Drafts to approve", "value": str(drafts_waiting), "change": "Saved but not yet approved", "is_demo": False},
            {"label": "Posts published", "value": str(published), "change": "Live on X", "is_demo": False},
        ],
    }
    return OverviewResponse.model_validate(overview)


@router.get("/api/dashboard/activity", response_model=ActivityListResponse, tags=["dashboard"])
def get_activity(session: Session = Depends(get_session)) -> ActivityListResponse:
    """Return a recent, read-only activity feed from persisted workspace records."""
    events: list[ActivityItem] = []
    for record in session.scalars(select(CampaignRecord).order_by(CampaignRecord.updated_at.desc()).limit(10)).all():
        occurred = record.updated_at
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=timezone.utc)
        events.append(ActivityItem(id=f"campaign:{record.id}", kind="campaign", title=record.name, detail=f"Campaign {record.status.lower()}", occurred_at=occurred.isoformat(), is_demo=record.is_demo))
    for record in session.scalars(select(DraftRecord).order_by(DraftRecord.updated_at.desc()).limit(10)).all():
        occurred = record.updated_at
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=timezone.utc)
        events.append(ActivityItem(id=f"draft:{record.id}", kind="draft", title=record.topic, detail=f"Draft {record.status}", occurred_at=occurred.isoformat(), is_demo=record.is_demo_generated))
    for record in session.scalars(select(CalendarRecord).order_by(CalendarRecord.scheduled_for.desc()).limit(10)).all():
        occurred = record.scheduled_for
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=timezone.utc)
        events.append(ActivityItem(id=f"calendar:{record.id}", kind="calendar", title=record.title, detail=f"Scheduled on {record.channel}", occurred_at=occurred.isoformat(), is_demo=record.is_demo))
    events.sort(key=lambda item: item.occurred_at, reverse=True)
    return ActivityListResponse(items=events[:12], total=len(events[:12]), is_demo=any(item.is_demo for item in events))


@router.get("/api/campaigns", response_model=CampaignListResponse, tags=["campaigns"])
def get_campaigns(
    session: Session = Depends(get_session),
    repository: CampaignRepository = Depends(_get_campaign_repository),
) -> CampaignListResponse:
    """Return persisted demo campaigns."""
    items = repository.list(session)
    return CampaignListResponse(items=items, total=len(items))


@router.post(
    "/api/campaigns",
    response_model=Campaign,
    status_code=status.HTTP_201_CREATED,
    tags=["campaigns"],
    summary="Create a persistent planning campaign for the Fundly demo workspace",
)
def create_campaign(
    request: CampaignCreateRequest,
    session: Session = Depends(get_session),
    repository: CampaignRepository = Depends(_get_campaign_repository),
) -> Campaign:
    """Create a planning entry; this does not schedule or publish content."""
    return repository.create(session, request)


@router.get("/api/campaigns/{campaign_id}", response_model=Campaign, tags=["campaigns"])
def get_campaign(
    campaign_id: str,
    session: Session = Depends(get_session),
    repository: CampaignRepository = Depends(_get_campaign_repository),
) -> Campaign:
    campaign = repository.get(session, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' was not found")
    return campaign


@router.patch("/api/campaigns/{campaign_id}", response_model=Campaign, tags=["campaigns"])
def update_campaign(
    campaign_id: str,
    request: CampaignUpdateRequest,
    session: Session = Depends(get_session),
    repository: CampaignRepository = Depends(_get_campaign_repository),
) -> Campaign:
    if not request.model_dump(exclude_unset=True):
        raise HTTPException(status_code=422, detail="Provide a campaign field to update")
    if any(value is None for value in request.model_dump(exclude_unset=True).values()):
        raise HTTPException(status_code=422, detail="Campaign fields cannot be set to null")
    updated = repository.update(session, campaign_id, request)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' was not found")
    return updated


@router.get("/api/content", response_model=ContentListResponse, tags=["content"])
async def get_content() -> ContentListResponse:
    """Return the in-memory sample content list."""
    return ContentListResponse(items=CONTENT, total=len(CONTENT))


@router.get("/api/calendar", response_model=CalendarListResponse, tags=["calendar"])
def get_calendar(
    session: Session = Depends(get_session),
    repository: CalendarRepository = Depends(_get_calendar_repository),
) -> CalendarListResponse:
    """List locally scheduled content entries."""
    items = repository.list(session)
    return CalendarListResponse(items=items, total=len(items), is_demo=True)


@router.post("/api/calendar", response_model=CalendarEntry, status_code=status.HTTP_201_CREATED, tags=["calendar"])
def schedule_calendar_entry(
    request: ScheduleCreateRequest,
    session: Session = Depends(get_session),
    repository: CalendarRepository = Depends(_get_calendar_repository),
) -> CalendarEntry:
    """Schedule an approved draft locally; no social post is sent."""
    try:
        return repository.schedule(session, request)
    except CalendarDraftNotFound as exc:
        raise HTTPException(status_code=404, detail=f"Draft '{request.draft_id}' was not found") from exc
    except CalendarDraftNotApproved as exc:
        raise HTTPException(status_code=409, detail="Only approved drafts can be scheduled locally") from exc
    except CalendarEntryAlreadyScheduled as exc:
        raise HTTPException(status_code=409, detail="This draft is already scheduled locally") from exc


@router.patch("/api/calendar/{entry_id}", response_model=CalendarEntry, tags=["calendar"])
def reschedule_calendar_entry(
    entry_id: str,
    request: ScheduleUpdateRequest,
    session: Session = Depends(get_session),
    repository: CalendarRepository = Depends(_get_calendar_repository),
) -> CalendarEntry:
    try:
        return repository.reschedule(session, entry_id, request)
    except CalendarEntryNotFound as exc:
        raise HTTPException(status_code=404, detail=f"Calendar entry '{entry_id}' was not found") from exc


@router.delete("/api/calendar/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["calendar"])
def unschedule_calendar_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    repository: CalendarRepository = Depends(_get_calendar_repository),
) -> None:
    try:
        repository.unschedule(session, entry_id)
    except CalendarEntryNotFound as exc:
        raise HTTPException(status_code=404, detail=f"Calendar entry '{entry_id}' was not found") from exc


_AI_ERRORS: list[tuple[type[Exception], int, str]] = [
    (AIConfigurationError, 503, "AI content generation is not configured. Set GEMINI_API_KEY in api/.env."),
    (AIInvalidModelConfigurationError, 503, "GEMINI_MODEL is invalid. Set it to a Gemini model identifier in api/.env."),
    (AIProviderTimeoutError, 504, "The AI provider timed out. Please try again."),
    (AIAuthenticationError, 502, "Gemini rejected the configured credentials or permissions. Check GEMINI_API_KEY and project access."),
    (AIModelUnavailableError, 502, "The configured Gemini model is unavailable. Check GEMINI_MODEL in api/.env."),
    (AIRateLimitError, 429, "Gemini rate or quota limit reached. Try later or check the provider quota."),
    (AIProviderConnectionError, 502, "Could not connect to Gemini. Check backend network access and try again."),
    (AIProviderUnavailableError, 502, "Gemini is temporarily unavailable. Please retry later."),
    (AIRequestRejectedError, 502, "Gemini rejected the generation request. Check the model and request configuration."),
    (AIInvalidResponseError, 502, "The AI provider returned content that could not be validated. Please retry."),
    (AIProviderError, 502, "The AI provider request failed. Please try again later."),
]


def _ai_http_error(exc: Exception) -> HTTPException:
    """Map an AI provider failure to a plain HTTP error (specific classes are listed before AIProviderError)."""
    for kind, code, detail in _AI_ERRORS:
        if isinstance(exc, kind):
            return HTTPException(status_code=code, detail=detail)
    return HTTPException(status_code=502, detail="The AI provider request failed. Please try again later.")


@router.post(
    "/api/content/generate",
    response_model=GeneratedContent,
    tags=["content"],
    summary="Generate an AI marketing draft for the Fundly brand",
)
async def generate_ai_content(request: ContentGenerationRequest, http_request: Request) -> GeneratedContent:
    """Generate validated content through the configured server-side AI provider."""
    generator: ContentGenerator = http_request.app.state.content_generator
    try:
        return await generator.generate(request)
    except ContentGenerationError as exc:
        raise _ai_http_error(exc) from exc


@router.get("/api/drafts", response_model=DraftListResponse, tags=["drafts"])
def list_drafts(
    session: Session = Depends(get_session),
    repository: DraftRepository = Depends(_get_draft_repository),
) -> DraftListResponse:
    """List saved drafts from persistent storage."""
    items = repository.list(session)
    return DraftListResponse(items=items, total=len(items))


@router.post(
    "/api/drafts",
    response_model=DraftResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["drafts"],
)
def create_draft(
    request: SaveDraftRequest,
    session: Session = Depends(get_session),
    repository: DraftRepository = Depends(_get_draft_repository),
) -> DraftResponse:
    """Save an editable draft in the database."""
    return repository.create(session, request)


def _image_info(row) -> DraftImageInfo:
    if row is None:
        return DraftImageInfo(has_image=False)
    return DraftImageInfo(has_image=True, content_type=row.content_type, size_bytes=len(row.data), alt_text=row.alt_text)


@router.post("/api/drafts/{draft_id}/image", response_model=DraftImageInfo, tags=["drafts"])
def attach_draft_image(
    draft_id: str,
    payload: DraftImageUpload,
    session: Session = Depends(get_session),
    service: DraftImageService = Depends(_get_image_service),
) -> DraftImageInfo:
    """Attach (or replace) the poster image posted with this draft. PNG or JPEG, base64, up to 5 MB."""
    try:
        row = service.save(session, draft_id, payload.data_base64, payload.alt_text)
    except ImageRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    return DraftImageInfo(has_image=True, content_type=row.content_type, size_bytes=len(row.data), alt_text=row.alt_text)


@router.get("/api/drafts/{draft_id}/image", tags=["drafts"], response_class=Response)
def get_draft_image(
    draft_id: str,
    session: Session = Depends(get_session),
    service: DraftImageService = Depends(_get_image_service),
) -> Response:
    """The attached image itself (for previews)."""
    row = service.get(session, draft_id)
    if row is None:
        raise HTTPException(status_code=404, detail="This draft has no image")
    return Response(content=row.data, media_type=row.content_type, headers={"Cache-Control": "no-store"})


@router.get("/api/drafts/{draft_id}/image/info", response_model=DraftImageInfo, tags=["drafts"])
def get_draft_image_info(
    draft_id: str,
    session: Session = Depends(get_session),
    service: DraftImageService = Depends(_get_image_service),
) -> DraftImageInfo:
    return _image_info(service.get(session, draft_id))


@router.delete("/api/drafts/{draft_id}/image", response_model=DraftImageInfo, tags=["drafts"])
def remove_draft_image(
    draft_id: str,
    session: Session = Depends(get_session),
    service: DraftImageService = Depends(_get_image_service),
) -> DraftImageInfo:
    service.delete(session, draft_id)
    return DraftImageInfo(has_image=False)


@router.delete("/api/drafts/{draft_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["drafts"])
def delete_draft(
    draft_id: str,
    session: Session = Depends(get_session),
    repository: DraftRepository = Depends(_get_draft_repository),
) -> Response:
    """Delete a draft (and its poster). Scheduled or already-posted drafts are refused."""
    try:
        found = repository.delete(session, draft_id)
    except DraftInUse as exc:
        raise HTTPException(status_code=409, detail=exc.reason) from exc
    if not found:
        raise HTTPException(status_code=404, detail=f"Draft '{draft_id}' was not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/api/drafts/{draft_id}", response_model=DraftResponse, tags=["drafts"])
def update_draft(
    draft_id: str,
    request: DraftUpdateRequest,
    session: Session = Depends(get_session),
    repository: DraftRepository = Depends(_get_draft_repository),
) -> DraftResponse:
    """Update text or status; approval never triggers publishing."""
    changes = request.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide caption, hashtags, or status to update")
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Draft fields cannot be set to null")

    try:
        updated = repository.update(session, draft_id, changes)
    except DraftVersionConflict as exc:
        raise HTTPException(status_code=409, detail="Draft changed concurrently; reload and retry") from exc
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Draft '{draft_id}' was not found")
    return updated


@router.post(
    "/api/posters/render",
    response_model=PosterResponse,
    tags=["posters"],
    summary="Render a branded Fundly poster as SVG",
)
def render_poster_endpoint(request: PosterRenderRequest) -> PosterResponse:
    """Render a template-based poster. Stateless: nothing is stored or published.

    The risk disclaimer is always included and cannot be disabled.
    """
    return render_poster(request)


def _get_knowledge(http_request: Request) -> FundlyKnowledge:
    return http_request.app.state.fundly_knowledge


def _fundly_status_response(knowledge_status, facts) -> FundlyKnowledgeStatus:
    def source(state) -> FundlySourceStatus:
        return FundlySourceStatus(
            enabled=state.enabled, facts=state.facts, skipped=state.skipped, error=state.error,
            refreshed_at=state.refreshed_at,
        )

    return FundlyKnowledgeStatus(
        file=source(knowledge_status.file),
        saved=source(knowledge_status.saved),
        api=source(knowledge_status.api),
        file_path=knowledge_status.file_path,
        total_facts=len(facts),
        facts=[FundlyFactItem(section=f.section, text=f.text) for f in facts],
    )


@router.get("/api/fundly/knowledge", response_model=FundlyKnowledgeStatus, tags=["fundly"])
async def fundly_knowledge_status(
    knowledge: FundlyKnowledge = Depends(_get_knowledge),
) -> FundlyKnowledgeStatus:
    """The approved Fundly facts the writer is using, and the health of each source."""
    status = await knowledge.status()
    return _fundly_status_response(status, await knowledge.facts())


@router.post("/api/fundly/knowledge/refresh", response_model=FundlyKnowledgeStatus, tags=["fundly"])
async def fundly_knowledge_refresh(
    knowledge: FundlyKnowledge = Depends(_get_knowledge),
) -> FundlyKnowledgeStatus:
    """Re-read the facts file and re-fetch the Fundly API now, ignoring the cache."""
    status = await knowledge.status(refresh=True)
    return _fundly_status_response(status, await knowledge.facts())


def _saved_facts_response(records, skipped: int = 0) -> SavedSiteFactsResponse:
    items = [
        SavedSiteFact(id=r.id, text=r.text, source_url=r.source_url, created_at=_aware_iso(r.created_at)) for r in records
    ]
    return SavedSiteFactsResponse(items=items, total=len(items), skipped=skipped)


def _aware_iso(value) -> str:
    return (value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)).isoformat()


@router.post("/api/fundly/site/scan", response_model=SiteScanResponse, tags=["fundly"])
async def fundly_site_scan(payload: SiteScanRequest, http_request: Request) -> SiteScanResponse:
    """Read one public page and propose facts from it. Nothing is saved or used until you approve it."""
    reader: SiteReader = http_request.app.state.site_reader
    generator: ContentGenerator = http_request.app.state.content_generator
    try:
        page = await reader.read(payload.url)
    except SiteReadError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    try:
        proposals = await generator.propose_facts(page.text, page.url)
    except ContentGenerationError as exc:
        raise _ai_http_error(exc) from exc
    return SiteScanResponse(url=page.url, title=page.title, page_chars=len(page.text), proposals=proposals)


@router.get("/api/fundly/site/facts", response_model=SavedSiteFactsResponse, tags=["fundly"])
def fundly_site_facts(session: Session = Depends(get_session)) -> SavedSiteFactsResponse:
    """Facts from the website that you approved."""
    return _saved_facts_response(site_facts.list_facts(session))


@router.post("/api/fundly/site/facts", response_model=SavedSiteFactsResponse, tags=["fundly"])
def fundly_site_facts_save(payload: SiteFactsSaveRequest, session: Session = Depends(get_session)) -> SavedSiteFactsResponse:
    """Save the facts you approved. Each is checked again; unsafe, duplicate or over-limit ones are skipped."""
    records, skipped = site_facts.add_facts(session, payload.url, payload.facts)
    return _saved_facts_response(records, skipped)


@router.delete("/api/fundly/site/facts/{fact_id}", response_model=SavedSiteFactsResponse, tags=["fundly"])
def fundly_site_fact_delete(fact_id: str, session: Session = Depends(get_session)) -> SavedSiteFactsResponse:
    if not site_facts.delete_fact(session, fact_id):
        raise HTTPException(status_code=404, detail="That fact was not found.")
    return _saved_facts_response(site_facts.list_facts(session))


@router.get("/api/x/status", response_model=XConnectionStatus, tags=["x"])
def x_status(
    session: Session = Depends(get_session),
    service: XConnectionService = Depends(_get_x_service),
) -> XConnectionStatus:
    """Whether X sign-in is configured and which account is connected (never any token)."""
    return XConnectionStatus(**service.status(session))


@router.post("/api/x/connect", response_model=XConnectStartResponse, tags=["x"])
def x_connect(
    session: Session = Depends(get_session),
    service: XConnectionService = Depends(_get_x_service),
) -> XConnectStartResponse:
    """Start X sign-in: returns the X authorization address for the browser to open."""
    try:
        return XConnectStartResponse(authorize_url=service.start_authorization(session))
    except XConnectionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/api/x/callback", tags=["x"], include_in_schema=False)
def x_callback(
    state: str = "",
    code: str = "",
    error: str = "",
    session: Session = Depends(get_session),
    service: XConnectionService = Depends(_get_x_service),
) -> RedirectResponse:
    """X sends the browser back here; finish sign-in, then return to the dashboard."""
    origin = service.settings.web_origin.rstrip("/")
    if error or not state or not code:
        return RedirectResponse(f"{origin}/?x=denied", status_code=303)
    try:
        service.complete_authorization(session, state=state, code=code)
    except XConnectionError as exc:
        from urllib.parse import quote

        return RedirectResponse(f"{origin}/?x=error&reason={quote(str(exc))}", status_code=303)
    return RedirectResponse(f"{origin}/?x=connected", status_code=303)


@router.post("/api/x/disconnect", response_model=XConnectionStatus, tags=["x"])
def x_disconnect(
    session: Session = Depends(get_session),
    service: XConnectionService = Depends(_get_x_service),
) -> XConnectionStatus:
    """Forget the saved X login (it can be revoked at x.com/settings/connected_apps)."""
    service.disconnect(session)
    return XConnectionStatus(**service.status(session))


@router.get("/api/analytics/summary", response_model=AnalyticsSummaryResponse, tags=["analytics"])
def analytics_summary(
    session: Session = Depends(get_session),
    service: AnalyticsService = Depends(_get_analytics_service),
) -> AnalyticsSummaryResponse:
    """Stored performance numbers for posts published to X (no call to X)."""
    return service.summary(session)


@router.post("/api/analytics/refresh", response_model=AnalyticsRefreshResponse, tags=["analytics"])
def analytics_refresh(
    session: Session = Depends(get_session),
    service: AnalyticsService = Depends(_get_analytics_service),
) -> AnalyticsRefreshResponse:
    """Fetch fresh numbers from X for published posts (billed per post by X, once per day)."""
    try:
        return service.refresh(session)
    except AnalyticsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def _mention_http(exc: MentionError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/api/mentions", response_model=MentionListResponse, tags=["mentions"])
def list_mentions(
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionListResponse:
    """Posts that mentioned the account, new ones first."""
    return MentionListResponse(items=service.list(session))


@router.post("/api/mentions/check", response_model=MentionCheckResponse, tags=["mentions"])
def check_mentions(
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionCheckResponse:
    """Fetch new mentions from X (up to 20 per check). Nothing is sent."""
    try:
        result = service.fetch(session)
    except MentionError as exc:
        raise _mention_http(exc) from exc
    return MentionCheckResponse(fetched=result.fetched, new=result.new, message=result.message)


@router.post("/api/mentions/{mention_id}/draft", response_model=MentionItem, tags=["mentions"])
async def draft_mention_reply(
    mention_id: str,
    http_request: Request,
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionItem:
    """Draft a reply with AI. You still review and approve it before anything is sent."""
    generator: ContentGenerator = http_request.app.state.content_generator
    try:
        text, username = service.context_for_draft(session, mention_id)
    except MentionError as exc:
        raise _mention_http(exc) from exc
    try:
        reply = await generator.generate_reply(text, username)
    except ContentGenerationError as exc:
        raise _ai_http_error(exc) from exc
    try:
        return service.save_draft(session, mention_id, reply)
    except MentionError as exc:
        raise _mention_http(exc) from exc


@router.patch("/api/mentions/{mention_id}", response_model=MentionItem, tags=["mentions"])
def edit_mention_reply(
    mention_id: str,
    payload: MentionDraftUpdate,
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionItem:
    try:
        return service.save_draft(session, mention_id, payload.draft_reply)
    except MentionError as exc:
        raise _mention_http(exc) from exc


@router.post("/api/mentions/{mention_id}/send", response_model=MentionSendResponse, tags=["mentions"])
def send_mention_reply(
    mention_id: str,
    payload: MentionSendRequest,
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionSendResponse:
    """Send one approved reply. Needs confirm=true; dry-run mode sends nothing."""
    try:
        result = service.send(session, mention_id, payload.text)
    except MentionError as exc:
        raise _mention_http(exc) from exc
    return MentionSendResponse(item=result.item, sent=result.sent, message=result.message)


@router.post("/api/mentions/{mention_id}/skip", response_model=MentionItem, tags=["mentions"])
def skip_mention(
    mention_id: str,
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionItem:
    try:
        return service.skip(session, mention_id)
    except MentionError as exc:
        raise _mention_http(exc) from exc


@router.post("/api/mentions/{mention_id}/block", response_model=MentionItem, tags=["mentions"])
def block_mention_author(
    mention_id: str,
    session: Session = Depends(get_session),
    service: MentionsService = Depends(_get_mentions_service),
) -> MentionItem:
    """Never reply to this person again."""
    try:
        return service.block(session, mention_id)
    except MentionError as exc:
        raise _mention_http(exc) from exc


@router.get("/api/publishing/status", response_model=PublishStatusResponse, tags=["publishing"])
def publishing_status(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishStatusResponse:
    """Current publishing mode, pause state and how many scheduled X posts are due."""
    return service.status(session)


@router.post("/api/publishing/pause", response_model=PublishStatusResponse, tags=["publishing"])
def pause_publishing(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishStatusResponse:
    """Emergency stop: nothing is processed until publishing is resumed."""
    service.set_paused(session, True)
    return service.status(session)


@router.post("/api/publishing/resume", response_model=PublishStatusResponse, tags=["publishing"])
def resume_publishing(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishStatusResponse:
    service.set_paused(session, False)
    return service.status(session)


@router.post("/api/publishing/run", response_model=PublishRunResponse, tags=["publishing"])
def run_publishing(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishRunResponse:
    """Process scheduled X posts that are due. Dry run only: nothing is sent to X."""
    try:
        return service.run_due(session)
    except LivePublishingUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="X_PUBLISH_MODE is set to live, but live posting is not set up. Set it to dry_run.",
        ) from exc
    except LiveNotArmed as exc:
        raise HTTPException(
            status_code=409,
            detail="Scheduled live posting is off. Use Post now, or arm scheduled posting after your first live post.",
        ) from exc


@router.get("/api/publishing/schedule", response_model=PublishScheduleResponse, tags=["publishing"])
def publishing_schedule(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishScheduleResponse:
    """Due times of scheduled X posts a run would act on (empty when paused or live posting is off)."""
    return service.schedule(session)


@router.get("/api/publishing/ready", response_model=PublishReadyResponse, tags=["publishing"])
def publishing_ready(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishReadyResponse:
    """Approved scheduled X posts that can be published by hand with Post now."""
    return service.ready(session)


@router.post("/api/publishing/post-now", response_model=PublishLogItem, tags=["publishing"])
def post_now(
    payload: PublishNowRequest,
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishLogItem:
    """Publish one scheduled X entry right now. Needs an explicit confirm; this is the manual approval."""
    try:
        return service.post_now(session, payload.calendar_entry_id)
    except PublishBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LivePublishingUnavailable as exc:
        raise HTTPException(status_code=503, detail="X_PUBLISH_MODE is set to live, but live posting is not set up.") from exc


def _link_tracking_status(session: Session) -> LinkTrackingStatus:
    with session.begin():
        enabled = link_tracking.is_enabled(session)
    before = "Start saving today: https://fundly.uk/start"
    return LinkTrackingStatus(
        enabled=enabled,
        domains=list(link_tracking.tracked_domains()),
        example_before=before,
        example_after=link_tracking.tag_links(before, "saving goals", "a1b2c3d4"),
        note=(
            "X charges more for a post that contains a link ($0.20 instead of $0.015 when checked on 2026-12-02). "
            "This switch only adds tracking codes to links you already have; it never adds links."
        ),
    )


@router.get("/api/link-tracking", response_model=LinkTrackingStatus, tags=["publishing"])
def get_link_tracking(session: Session = Depends(get_session)) -> LinkTrackingStatus:
    """Whether Fundly links get UTM tags when posts are published (off by default)."""
    return _link_tracking_status(session)


@router.post("/api/link-tracking", response_model=LinkTrackingStatus, tags=["publishing"])
def set_link_tracking(body: LinkTrackingUpdate, session: Session = Depends(get_session)) -> LinkTrackingStatus:
    """Turn UTM tagging on or off. Takes effect for posts published after the change."""
    link_tracking.set_enabled(session, body.enabled)
    return _link_tracking_status(session)


@router.post("/api/publishing/arm", response_model=PublishStatusResponse, tags=["publishing"])
def arm_publishing(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishStatusResponse:
    """Allow scheduled live posting. Refused until one post has been published by hand."""
    try:
        return service.set_armed(session, True)
    except PublishBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/publishing/disarm", response_model=PublishStatusResponse, tags=["publishing"])
def disarm_publishing(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishStatusResponse:
    """Turn scheduled live posting off again."""
    return service.set_armed(session, False)


@router.get("/api/publishing/log", response_model=PublishLogResponse, tags=["publishing"])
def publishing_log(
    session: Session = Depends(get_session),
    service: PublishService = Depends(_get_publish_service),
) -> PublishLogResponse:
    """Most recent publish attempts, newest first."""
    items = service.log(session)
    return PublishLogResponse(items=items, total=len(items))


def _log_database_failure(context: str, error: Exception) -> None:
    original = getattr(error, "orig", error)
    driver_code = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    logger.error(
        "Database %s failed (exception=%s, sqlstate=%s)",
        context,
        type(error).__name__,
        driver_code or "unavailable",
    )


def create_app(
    session_factory: sessionmaker[Session] | None = None,
    repository: DraftRepository | None = None,
    content_generator: ContentGenerator | None = None,
    campaign_repository: CampaignRepository | None = None,
    calendar_repository: CalendarRepository | None = None,
    publish_service: PublishService | None = None,
    x_service: XConnectionService | None = None,
    mentions_service: MentionsService | None = None,
    analytics_service: AnalyticsService | None = None,
    knowledge: FundlyKnowledge | None = None,
    site_reader: SiteReader | None = None,
) -> FastAPI:
    """Create an app with an injectable session factory for isolated tests."""
    application = FastAPI(
        title="Fundly AI Marketing Agent API",
        description=(
            "Dashboard metrics and scheduled content are sample data. Content generation uses "
            "a configured server-side AI provider; approval does not publish or post content."
        ),
        version="0.2.0",
    )
    application.state.session_factory = session_factory or SessionFactory
    application.state.draft_repository = repository or DraftRepository()
    application.state.fundly_knowledge = knowledge or FundlyKnowledge()
    application.state.site_reader = site_reader or SiteReader()

    def _saved_site_facts() -> list[Fact]:
        with application.state.session_factory() as session:
            return [Fact(record.text, site_facts.SECTION) for record in site_facts.list_facts(session)]

    application.state.fundly_knowledge.set_saved_provider(_saved_site_facts)
    application.state.content_generator = content_generator or ContentGenerator(
        knowledge=application.state.fundly_knowledge
    )
    application.state.campaign_repository = campaign_repository or CampaignRepository()
    application.state.calendar_repository = calendar_repository or CalendarRepository()
    application.state.image_service = DraftImageService()
    application.state.x_service = x_service or XConnectionService(load_x_settings())
    application.state.publish_service = publish_service or PublishService(
        live_poster_factory=build_live_poster_factory(application.state.session_factory, application.state.x_service)
    )
    application.state.analytics_service = analytics_service or AnalyticsService(application.state.x_service)
    application.state.mentions_service = mentions_service or MentionsService(
        application.state.x_service, application.state.publish_service
    )
    install_access_control(application)  # added before CORS so CORS wraps it and 401s carry CORS headers
    extra_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000", *extra_origins],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    application.include_router(router)

    @application.exception_handler(OperationalError)
    async def database_unavailable(_request: Request, error: OperationalError) -> JSONResponse:
        _log_database_failure("connection", error)
        return JSONResponse(status_code=503, content={"detail": "Draft storage is temporarily unavailable"})

    @application.exception_handler(IntegrityError)
    async def database_integrity_conflict(_request: Request, error: IntegrityError) -> JSONResponse:
        _log_database_failure("constraint", error)
        return JSONResponse(status_code=409, content={"detail": "Draft could not be saved because of a data conflict"})

    @application.exception_handler(DBAPIError)
    async def database_driver_error(_request: Request, error: DBAPIError) -> JSONResponse:
        _log_database_failure("operation", error)
        if error.connection_invalidated:
            return JSONResponse(status_code=503, content={"detail": "Draft storage is temporarily unavailable"})
        return JSONResponse(status_code=500, content={"detail": "Draft storage operation failed"})

    @application.exception_handler(SQLAlchemyError)
    async def database_internal_error(_request: Request, error: SQLAlchemyError) -> JSONResponse:
        _log_database_failure("operation", error)
        return JSONResponse(status_code=500, content={"detail": "Draft storage operation failed"})

    return application


app = create_app()
