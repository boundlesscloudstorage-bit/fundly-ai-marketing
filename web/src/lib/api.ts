export interface Metric {
  label: string;
  value: string;
  change: string;
  is_demo: boolean;
}

export interface OverviewResponse {
  brand_id: string;
  brand_name: string;
  period: string;
  metrics: Metric[];
  is_demo: boolean;
}

export interface ActivityItem {
  id: string;
  kind: "campaign" | "draft" | "calendar";
  title: string;
  detail: string;
  occurred_at: string;
  is_demo: boolean;
}

export interface ActivityListResponse {
  items: ActivityItem[];
  total: number;
  is_demo: boolean;
}

export interface Campaign {
  id: string;
  brand_id: string;
  name: string;
  channel: string;
  status: string;
  progress: number;
  target_date: string;
  is_demo: boolean;
}

export interface CampaignListResponse {
  items: Campaign[];
  total: number;
  is_demo: boolean;
}

export type CampaignChannel = "Instagram" | "LinkedIn" | "X" | "Facebook" | "Email";
export type CampaignObjective = "awareness" | "education" | "consideration" | "engagement";

export interface CampaignCreateRequest {
  name: string;
  channel: CampaignChannel;
  objective: CampaignObjective;
  target_date: string;
}

export type CampaignUpdateRequest = Partial<CampaignCreateRequest>;

export interface ContentItem {
  id: string;
  brand_id: string;
  channel: string;
  title: string;
  body: string;
  status: string;
  scheduled_for: string;
  is_ai_generated_example: boolean;
}

export interface ContentListResponse {
  items: ContentItem[];
  total: number;
  is_demo: boolean;
}

export interface CalendarEntry extends ContentItem {
  draft_id: string | null;
}

export interface CalendarListResponse {
  items: CalendarEntry[];
  total: number;
  is_demo: boolean;
}

export type Platform = "x" | "linkedin" | "instagram" | "facebook";
export type ContentObjective = "brand_awareness" | "engagement" | "education" | "product_promotion";
export type ContentTone = "professional" | "inspiring" | "friendly" | "persuasive";
export type DraftStatus = "draft" | "approved";

export interface ContentGenerationRequest {
  topic: string;
  platform: Platform;
  objective: ContentObjective;
  tone: ContentTone;
  keywords?: string;
}

export interface GeneratedContent {
  topic: string;
  caption: string;
  hashtags: string[];
  platform: Platform;
  objective: ContentObjective;
  tone: ContentTone;
  character_count: number;
  is_demo_generated: boolean;
}

export interface SaveDraftRequest {
  topic: string;
  caption: string;
  hashtags: string[];
  platform: Platform;
  objective: ContentObjective;
  tone: ContentTone;
  is_demo_generated?: boolean;
}

export interface SavedDraft extends GeneratedContent {
  id: string;
  brand_id: string;
  status: DraftStatus;
  created_at: string;
  updated_at: string;
}

export interface DraftListResponse {
  items: SavedDraft[];
  total: number;
  is_demo: boolean;
}

export type ApiResource<T> =
  | { status: "loading" }
  | { status: "success"; data: T }
  | { status: "error"; message: string };

// "same-origin" (used when hosted) sends calls to this site's own /api, where a server-side proxy adds the secret key.
const configuredApiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
export const API_BASE_URL = configuredApiBase === "same-origin" ? "" : configuredApiBase.replace(/\/$/, "");

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isBoolean(value: unknown): value is boolean {
  return typeof value === "boolean";
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(isString);
}

function isPlatform(value: unknown): value is Platform {
  return value === "x" || value === "linkedin" || value === "instagram" || value === "facebook";
}

function isObjective(value: unknown): value is ContentObjective {
  return value === "brand_awareness" || value === "engagement" || value === "education" || value === "product_promotion";
}

function isTone(value: unknown): value is ContentTone {
  return value === "professional" || value === "inspiring" || value === "friendly" || value === "persuasive";
}

function isDraftStatus(value: unknown): value is DraftStatus {
  return value === "draft" || value === "approved";
}

function isMetric(value: unknown): value is Metric {
  return (
    isRecord(value) &&
    isString(value.label) &&
    isString(value.value) &&
    isString(value.change) &&
    isBoolean(value.is_demo)
  );
}

export function isOverviewResponse(value: unknown): value is OverviewResponse {
  return (
    isRecord(value) &&
    isString(value.brand_id) &&
    isString(value.brand_name) &&
    isString(value.period) &&
    Array.isArray(value.metrics) &&
    value.metrics.every(isMetric) &&
    isBoolean(value.is_demo)
  );
}

export function isActivityListResponse(value: unknown): value is ActivityListResponse {
  if (!isRecord(value) || !Array.isArray(value.items) || !isNumber(value.total) || typeof value.is_demo !== "boolean") return false;
  return value.items.every((item) => isRecord(item) && isString(item.id) && (item.kind === "campaign" || item.kind === "draft" || item.kind === "calendar") && isString(item.title) && isString(item.detail) && isString(item.occurred_at) && typeof item.is_demo === "boolean");
}

export function getActivity(): Promise<ActivityListResponse> {
  return requestApiData("/api/dashboard/activity", isActivityListResponse);
}

function isCampaign(value: unknown): value is Campaign {
  return (
    isRecord(value) &&
    isString(value.id) &&
    isString(value.brand_id) &&
    isString(value.name) &&
    isString(value.channel) &&
    isString(value.status) &&
    typeof value.progress === "number" &&
    Number.isInteger(value.progress) &&
    value.progress >= 0 &&
    value.progress <= 100 &&
    isString(value.target_date) &&
    isBoolean(value.is_demo)
  );
}

export function isCampaignListResponse(value: unknown): value is CampaignListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(isCampaign) &&
    typeof value.total === "number" &&
    Number.isInteger(value.total) &&
    value.total >= 0 &&
    isBoolean(value.is_demo)
  );
}

function isContentItem(value: unknown): value is ContentItem {
  return (
    isRecord(value) &&
    isString(value.id) &&
    isString(value.brand_id) &&
    isString(value.channel) &&
    isString(value.title) &&
    isString(value.body) &&
    isString(value.status) &&
    isString(value.scheduled_for) &&
    isBoolean(value.is_ai_generated_example)
  );
}

export function isContentListResponse(value: unknown): value is ContentListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(isContentItem) &&
    typeof value.total === "number" &&
    Number.isInteger(value.total) &&
    value.total >= 0 &&
    isBoolean(value.is_demo)
  );
}

export function isGeneratedContent(value: unknown): value is GeneratedContent {
  return (
    isRecord(value) &&
    isString(value.topic) &&
    isString(value.caption) &&
    isStringArray(value.hashtags) &&
    isPlatform(value.platform) &&
    isObjective(value.objective) &&
    isTone(value.tone) &&
    typeof value.character_count === "number" &&
    Number.isInteger(value.character_count) &&
    value.character_count === Array.from(value.caption).length &&
    isBoolean(value.is_demo_generated)
  );
}

export function isSavedDraftResponse(value: unknown): value is SavedDraft {
  return (
    isRecord(value) &&
    isGeneratedContent(value) &&
    isString(value.id) &&
    isString(value.brand_id) &&
    isDraftStatus(value.status) &&
    isString(value.created_at) &&
    isString(value.updated_at)
  );
}

export function isDraftListResponse(value: unknown): value is DraftListResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(isSavedDraftResponse) &&
    typeof value.total === "number" &&
    Number.isInteger(value.total) &&
    value.total >= 0 &&
    isBoolean(value.is_demo)
  );
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
}

function errorDetail(payload: unknown): string | null {
  if (!isRecord(payload) || !("detail" in payload)) return null;
  if (isString(payload.detail)) return payload.detail;
  if (Array.isArray(payload.detail)) {
    const messages = payload.detail
      .filter(isRecord)
      .map((entry) => entry.msg)
      .filter(isString)
      .map((message) => message.replace(/^Value error, /, ""));
    if (messages.length) return messages.join("; ");
  }
  return null;
}

export async function requestApiData<T>(
  path: string,
  validate: (value: unknown) => value is T,
  options: ApiRequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  });

  if (!response.ok) {
    let detail: string | null = null;
    try {
      detail = errorDetail(await response.json());
    } catch {
      // Return a status-based message if the server response is not JSON.
    }
    throw new Error(detail ?? `The API returned ${response.status} ${response.statusText}.`);
  }

  if (response.status === 204) return undefined as T;

  const payload: unknown = await response.json();
  if (!validate(payload)) {
    throw new Error("The API returned data in an unexpected format.");
  }

  return payload;
}

export function fetchApiData<T>(
  path: string,
  validate: (value: unknown) => value is T,
  signal: AbortSignal,
): Promise<T> {
  return requestApiData(path, validate, { signal });
}

export function createCampaign(request: CampaignCreateRequest): Promise<Campaign> {
  return requestApiData("/api/campaigns", isCampaign, {
    method: "POST",
    body: request,
  });
}

export function updateCampaign(id: string, request: CampaignUpdateRequest): Promise<Campaign> {
  return requestApiData(`/api/campaigns/${encodeURIComponent(id)}`, isCampaign, {
    method: "PATCH",
    body: request,
  });
}

export interface ScheduleCreateRequest {
  draft_id: string;
  scheduled_for: string;
}

export function scheduleDraft(request: ScheduleCreateRequest): Promise<CalendarEntry> {
  return requestApiData("/api/calendar", isCalendarEntry, { method: "POST", body: request });
}

function isCalendarEntry(value: unknown): value is CalendarEntry {
  if (!isRecord(value) || !isContentItem(value)) return false;
  return value.draft_id === null || isString(value.draft_id);
}

export function isCalendarListResponse(value: unknown): value is CalendarListResponse {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(isCalendarEntry) && typeof value.total === "number" && Number.isInteger(value.total) && value.total >= 0 && isBoolean(value.is_demo);
}

export function rescheduleCalendarEntry(id: string, scheduledFor: string): Promise<CalendarEntry> {
  return requestApiData(`/api/calendar/${encodeURIComponent(id)}`, isCalendarEntry, { method: "PATCH", body: { scheduled_for: scheduledFor } });
}

export async function unscheduleCalendarEntry(id: string): Promise<void> {
  await requestApiData(`/api/calendar/${encodeURIComponent(id)}`, (value): value is undefined => value === undefined, { method: "DELETE" });
}

export type PosterTemplate = "quote" | "tip" | "feature" | "announcement";
export type PosterFormat = "landscape" | "square";
export type PosterTheme = "violet" | "midnight" | "sunrise";

export interface PosterRenderRequest {
  template: PosterTemplate;
  format: PosterFormat;
  theme: PosterTheme;
  headline: string;
  body?: string;
  cta?: string;
}

export interface PosterResponse {
  template: PosterTemplate;
  format: PosterFormat;
  theme: PosterTheme;
  width: number;
  height: number;
  svg: string;
  alt_text: string;
  disclaimer: string;
}

export function isPosterResponse(value: unknown): value is PosterResponse {
  return (
    isRecord(value) &&
    (value.template === "quote" || value.template === "tip" || value.template === "feature" || value.template === "announcement") &&
    (value.format === "landscape" || value.format === "square") &&
    (value.theme === "violet" || value.theme === "midnight" || value.theme === "sunrise") &&
    isNumber(value.width) &&
    isNumber(value.height) &&
    isString(value.svg) &&
    value.svg.startsWith("<svg") &&
    isString(value.alt_text) &&
    isString(value.disclaimer)
  );
}

export function renderPoster(request: PosterRenderRequest, signal?: AbortSignal): Promise<PosterResponse> {
  return requestApiData("/api/posters/render", isPosterResponse, { method: "POST", body: request, signal });
}

export type PublishLogStatus = "dry_run" | "published" | "failed" | "blocked";

export interface PublishLogItem {
  id: string;
  calendar_entry_id: string;
  draft_id: string | null;
  mode: string;
  status: PublishLogStatus;
  text: string;
  external_id: string | null;
  reason: string | null;
  created_at: string;
}

export interface PublishLogResponse {
  items: PublishLogItem[];
  total: number;
}

export interface PublishStatusResponse {
  mode: string;
  paused: boolean;
  due_count: number;
  attention_count: number;
  live_available: boolean;
  live_armed: boolean;
  note: string;
}

export interface PublishRunResponse {
  mode: string;
  paused: boolean;
  processed: number;
  items: PublishLogItem[];
}

function isNullableString(value: unknown): value is string | null {
  return value === null || isString(value);
}

function isPublishLogItem(value: unknown): value is PublishLogItem {
  return (
    isRecord(value) &&
    isString(value.id) &&
    isString(value.calendar_entry_id) &&
    isNullableString(value.draft_id) &&
    isString(value.mode) &&
    (value.status === "dry_run" || value.status === "published" || value.status === "failed" || value.status === "blocked") &&
    isString(value.text) &&
    isNullableString(value.external_id) &&
    isNullableString(value.reason) &&
    isString(value.created_at)
  );
}

export function isPublishLogResponse(value: unknown): value is PublishLogResponse {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(isPublishLogItem) && isNumber(value.total);
}

export function isPublishStatusResponse(value: unknown): value is PublishStatusResponse {
  return (
    isRecord(value) &&
    isString(value.mode) &&
    isBoolean(value.paused) &&
    isNumber(value.due_count) &&
    isNumber(value.attention_count) &&
    isBoolean(value.live_available) &&
    isBoolean(value.live_armed) &&
    isString(value.note)
  );
}

export function isPublishRunResponse(value: unknown): value is PublishRunResponse {
  return (
    isRecord(value) &&
    isString(value.mode) &&
    isBoolean(value.paused) &&
    isNumber(value.processed) &&
    Array.isArray(value.items) &&
    value.items.every(isPublishLogItem)
  );
}

export function getPublishingStatus(signal?: AbortSignal): Promise<PublishStatusResponse> {
  return requestApiData("/api/publishing/status", isPublishStatusResponse, { signal });
}

export function getPublishingLog(signal?: AbortSignal): Promise<PublishLogResponse> {
  return requestApiData("/api/publishing/log", isPublishLogResponse, { signal });
}

export function setPublishingPaused(paused: boolean): Promise<PublishStatusResponse> {
  return requestApiData(`/api/publishing/${paused ? "pause" : "resume"}`, isPublishStatusResponse, { method: "POST" });
}

export function runPublishing(): Promise<PublishRunResponse> {
  return requestApiData("/api/publishing/run", isPublishRunResponse, { method: "POST" });
}

export type XConnectionStatus = {
  configured: boolean;
  connected: boolean;
  needs_reconnect: boolean;
  username: string | null;
  scopes: string[];
  connected_at: string | null;
};

export function isXConnectionStatus(value: unknown): value is XConnectionStatus {
  return (
    isRecord(value) &&
    isBoolean(value.configured) &&
    isBoolean(value.connected) &&
    isBoolean(value.needs_reconnect) &&
    (value.username === null || isString(value.username)) &&
    isStringArray(value.scopes) &&
    (value.connected_at === null || isString(value.connected_at))
  );
}

export function getXStatus(signal?: AbortSignal): Promise<XConnectionStatus> {
  return requestApiData("/api/x/status", isXConnectionStatus, { signal });
}

export async function startXConnect(): Promise<string> {
  const result = await requestApiData(
    "/api/x/connect",
    (value): value is { authorize_url: string } => isRecord(value) && isString(value.authorize_url),
    { method: "POST" },
  );
  return result.authorize_url;
}

export function disconnectX(): Promise<XConnectionStatus> {
  return requestApiData("/api/x/disconnect", isXConnectionStatus, { method: "POST" });
}

export interface PublishReadyItem {
  calendar_entry_id: string;
  draft_id: string;
  text: string;
  scheduled_for: string;
  has_image: boolean;
}

export function isPublishReadyResponse(value: unknown): value is { items: PublishReadyItem[] } {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(
      (item) =>
        isRecord(item) &&
        isString(item.calendar_entry_id) &&
        isString(item.draft_id) &&
        isString(item.text) &&
        isString(item.scheduled_for) &&
        isBoolean(item.has_image),
    )
  );
}

export function getPublishingReady(signal?: AbortSignal): Promise<{ items: PublishReadyItem[] }> {
  return requestApiData("/api/publishing/ready", isPublishReadyResponse, { signal });
}

export function postEntryNow(calendarEntryId: string): Promise<PublishLogItem> {
  return requestApiData("/api/publishing/post-now", isPublishLogItem, {
    method: "POST",
    body: { calendar_entry_id: calendarEntryId, confirm: true },
  });
}

export function setScheduledPostingArmed(armed: boolean): Promise<PublishStatusResponse> {
  return requestApiData(`/api/publishing/${armed ? "arm" : "disarm"}`, isPublishStatusResponse, { method: "POST" });
}

export interface DraftImageInfo {
  has_image: boolean;
  content_type: string | null;
  size_bytes: number;
  alt_text: string;
}

export function isDraftImageInfo(value: unknown): value is DraftImageInfo {
  return (
    isRecord(value) &&
    isBoolean(value.has_image) &&
    (value.content_type === null || isString(value.content_type)) &&
    isNumber(value.size_bytes) &&
    isString(value.alt_text)
  );
}

export function draftImageUrl(draftId: string, cacheKey?: string | number): string {
  return `${API_BASE_URL}/api/drafts/${encodeURIComponent(draftId)}/image${cacheKey === undefined ? "" : `?v=${cacheKey}`}`;
}

export function getDraftImageInfo(draftId: string, signal?: AbortSignal): Promise<DraftImageInfo> {
  return requestApiData(`/api/drafts/${encodeURIComponent(draftId)}/image/info`, isDraftImageInfo, { signal });
}

export function attachDraftImage(draftId: string, dataBase64: string, altText: string): Promise<DraftImageInfo> {
  return requestApiData(`/api/drafts/${encodeURIComponent(draftId)}/image`, isDraftImageInfo, {
    method: "POST",
    body: { data_base64: dataBase64, alt_text: altText },
  });
}

export function removeDraftImage(draftId: string): Promise<DraftImageInfo> {
  return requestApiData(`/api/drafts/${encodeURIComponent(draftId)}/image`, isDraftImageInfo, { method: "DELETE" });
}

export type MentionStatus = "new" | "replied" | "skipped" | "failed";

export interface MentionItem {
  id: string;
  author_username: string;
  author_name: string;
  text: string;
  posted_at: string;
  status: MentionStatus;
  draft_reply: string | null;
  reason: string | null;
  reply_external_id: string | null;
}

export interface MentionSendResponse {
  item: MentionItem;
  sent: boolean;
  message: string;
}

export function isMentionItem(value: unknown): value is MentionItem {
  return (
    isRecord(value) &&
    isString(value.id) &&
    isString(value.author_username) &&
    isString(value.author_name) &&
    isString(value.text) &&
    isString(value.posted_at) &&
    (value.status === "new" || value.status === "replied" || value.status === "skipped" || value.status === "failed") &&
    (value.draft_reply === null || isString(value.draft_reply)) &&
    (value.reason === null || isString(value.reason)) &&
    (value.reply_external_id === null || isString(value.reply_external_id))
  );
}

export function getMentions(signal?: AbortSignal): Promise<{ items: MentionItem[] }> {
  return requestApiData(
    "/api/mentions",
    (value): value is { items: MentionItem[] } => isRecord(value) && Array.isArray(value.items) && value.items.every(isMentionItem),
    { signal },
  );
}

export function checkMentions(): Promise<{ fetched: number; new: number; message: string }> {
  return requestApiData(
    "/api/mentions/check",
    (value): value is { fetched: number; new: number; message: string } =>
      isRecord(value) && isNumber(value.fetched) && isNumber(value.new) && isString(value.message),
    { method: "POST" },
  );
}

const mentionPath = (id: string) => `/api/mentions/${encodeURIComponent(id)}`;

export function draftMentionReply(id: string): Promise<MentionItem> {
  return requestApiData(`${mentionPath(id)}/draft`, isMentionItem, { method: "POST" });
}

export function sendMentionReply(id: string, text: string): Promise<MentionSendResponse> {
  return requestApiData(
    `${mentionPath(id)}/send`,
    (value): value is MentionSendResponse =>
      isRecord(value) && isMentionItem(value.item) && isBoolean(value.sent) && isString(value.message),
    { method: "POST", body: { text, confirm: true } },
  );
}

export function skipMention(id: string): Promise<MentionItem> {
  return requestApiData(`${mentionPath(id)}/skip`, isMentionItem, { method: "POST" });
}

export function blockMentionAuthor(id: string): Promise<MentionItem> {
  return requestApiData(`${mentionPath(id)}/block`, isMentionItem, { method: "POST" });
}

export interface AnalyticsPostItem {
  post_id: string;
  text: string;
  posted_at: string;
  impressions: number;
  likes: number;
  replies: number;
  reposts: number;
  quotes: number;
  bookmarks: number;
  engagements: number;
  engagement_rate: number | null;
  has_numbers: boolean;
}

export interface AnalyticsSummary {
  totals: {
    posts: number;
    impressions: number;
    engagements: number;
    engagement_rate: number | null;
    mentions_received: number;
    replies_sent: number;
  };
  items: AnalyticsPostItem[];
  top_post_id: string | null;
  last_refreshed: string | null;
}

function isAnalyticsItem(value: unknown): value is AnalyticsPostItem {
  return (
    isRecord(value) &&
    isString(value.post_id) &&
    isString(value.text) &&
    isString(value.posted_at) &&
    isNumber(value.impressions) &&
    isNumber(value.likes) &&
    isNumber(value.replies) &&
    isNumber(value.reposts) &&
    isNumber(value.quotes) &&
    isNumber(value.bookmarks) &&
    isNumber(value.engagements) &&
    (value.engagement_rate === null || isNumber(value.engagement_rate)) &&
    isBoolean(value.has_numbers)
  );
}

export function isAnalyticsSummary(value: unknown): value is AnalyticsSummary {
  if (!isRecord(value) || !isRecord(value.totals) || !Array.isArray(value.items)) return false;
  const totals = value.totals;
  return (
    isNumber(totals.posts) &&
    isNumber(totals.impressions) &&
    isNumber(totals.engagements) &&
    (totals.engagement_rate === null || isNumber(totals.engagement_rate)) &&
    isNumber(totals.mentions_received) &&
    isNumber(totals.replies_sent) &&
    value.items.every(isAnalyticsItem) &&
    (value.top_post_id === null || isString(value.top_post_id)) &&
    (value.last_refreshed === null || isString(value.last_refreshed))
  );
}

export function getAnalyticsSummary(signal?: AbortSignal): Promise<AnalyticsSummary> {
  return requestApiData("/api/analytics/summary", isAnalyticsSummary, { signal });
}

export function refreshAnalytics(): Promise<{ updated: number; missing: number; message: string }> {
  return requestApiData(
    "/api/analytics/refresh",
    (value): value is { updated: number; missing: number; message: string } =>
      isRecord(value) && isNumber(value.updated) && isNumber(value.missing) && isString(value.message),
    { method: "POST" },
  );
}


export type FundlySourceStatus = {
  enabled: boolean;
  facts: number;
  skipped: number;
  error: string;
  refreshed_at: number | null;
};

export type FundlyKnowledgeStatus = {
  file: FundlySourceStatus;
  saved: FundlySourceStatus;
  api: FundlySourceStatus;
  file_path: string;
  total_facts: number;
  facts: { section: string; text: string }[];
};

function isFundlySourceStatus(value: unknown): value is FundlySourceStatus {
  return (
    isRecord(value) &&
    isBoolean(value.enabled) &&
    isNumber(value.facts) &&
    isNumber(value.skipped) &&
    isString(value.error) &&
    (value.refreshed_at === null || isNumber(value.refreshed_at))
  );
}

export function isFundlyKnowledgeStatus(value: unknown): value is FundlyKnowledgeStatus {
  return (
    isRecord(value) &&
    isFundlySourceStatus(value.file) &&
    isFundlySourceStatus(value.saved) &&
    isFundlySourceStatus(value.api) &&
    isString(value.file_path) &&
    isNumber(value.total_facts) &&
    Array.isArray(value.facts) &&
    value.facts.every((fact) => isRecord(fact) && isString(fact.section) && isString(fact.text))
  );
}

export function getFundlyKnowledge(signal?: AbortSignal): Promise<FundlyKnowledgeStatus> {
  return requestApiData("/api/fundly/knowledge", isFundlyKnowledgeStatus, { signal });
}

export function refreshFundlyKnowledge(): Promise<FundlyKnowledgeStatus> {
  return requestApiData("/api/fundly/knowledge/refresh", isFundlyKnowledgeStatus, { method: "POST" });
}


export type LinkTrackingStatus = {
  enabled: boolean;
  domains: string[];
  example_before: string;
  example_after: string;
  note: string;
};

export function isLinkTrackingStatus(value: unknown): value is LinkTrackingStatus {
  return (
    isRecord(value) &&
    isBoolean(value.enabled) &&
    isStringArray(value.domains) &&
    isString(value.example_before) &&
    isString(value.example_after) &&
    isString(value.note)
  );
}

export function getLinkTracking(signal?: AbortSignal): Promise<LinkTrackingStatus> {
  return requestApiData("/api/link-tracking", isLinkTrackingStatus, { signal });
}

export function setLinkTracking(enabled: boolean): Promise<LinkTrackingStatus> {
  return requestApiData("/api/link-tracking", isLinkTrackingStatus, { method: "POST", body: { enabled } });
}

// ---- Scheduler memory (served by the dashboard Worker; absent when running against the local API) ----
export type SchedulerState = {
  scheduled_count: number;
  waiting_count: number;
  next_due: string | null;
  refreshed_at: string | null;
  last_run: { at: string; ok: boolean; reason?: string; status?: number } | null;
};

export function isSchedulerState(value: unknown): value is SchedulerState {
  return isRecord(value) && isNumber(value.scheduled_count) && isNumber(value.waiting_count);
}

export type PublishSchedule = { will_run: boolean; due_times: string[] };

export function isPublishSchedule(value: unknown): value is PublishSchedule {
  return isRecord(value) && isBoolean(value.will_run) && Array.isArray(value.due_times) && value.due_times.every((time) => typeof time === "string");
}

export function getPublishSchedule(signal?: AbortSignal): Promise<PublishSchedule> {
  return requestApiData("/api/publishing/schedule", isPublishSchedule, { signal });
}

/** Resolves to null when the scheduler storage is not available (local API or not set up yet). */
export async function getSchedulerState(signal?: AbortSignal): Promise<SchedulerState | null> {
  const response = await fetch(`${API_BASE_URL}/api/_state`, { headers: { Accept: "application/json" }, signal });
  if (!response.ok) return null;
  const payload: unknown = await response.json().catch(() => null);
  return isSchedulerState(payload) ? payload : null;
}

/** Give the scheduler the current list of due times so it knows when to wake up. */
export function syncSchedulerSchedule(dueTimes: string[]): Promise<SchedulerState> {
  return requestApiData("/api/_sync", isSchedulerState, { method: "POST", body: { due_times: dueTimes } });
}

/** Same as syncSchedulerSchedule, but survives the page closing. */
export function beaconSchedulerSchedule(dueTimes: string[]): void {
  try {
    navigator.sendBeacon(`${API_BASE_URL}/api/_sync`, new Blob([JSON.stringify({ due_times: dueTimes })], { type: "application/json" }));
  } catch {
    // best effort; the 6-hour safety check covers a missed update
  }
}

// ---- Facts learned from the website (read the page, propose facts, you approve) ----
export type SiteScanResponse = { url: string; title: string; page_chars: number; proposals: string[] };
export type SavedSiteFact = { id: string; text: string; source_url: string; created_at: string };
export type SavedSiteFactsResponse = { items: SavedSiteFact[]; total: number; skipped: number };

export function isSiteScanResponse(value: unknown): value is SiteScanResponse {
  return isRecord(value) && isString(value.url) && isString(value.title) && isNumber(value.page_chars) && isStringArray(value.proposals);
}

export function isSavedSiteFactsResponse(value: unknown): value is SavedSiteFactsResponse {
  return (
    isRecord(value) &&
    isNumber(value.total) &&
    isNumber(value.skipped) &&
    Array.isArray(value.items) &&
    value.items.every((item) => isRecord(item) && isString(item.id) && isString(item.text) && isString(item.source_url) && isString(item.created_at))
  );
}

export function scanSite(url: string): Promise<SiteScanResponse> {
  return requestApiData("/api/fundly/site/scan", isSiteScanResponse, { method: "POST", body: { url } });
}

export function getSavedSiteFacts(signal?: AbortSignal): Promise<SavedSiteFactsResponse> {
  return requestApiData("/api/fundly/site/facts", isSavedSiteFactsResponse, { signal });
}

export function saveSiteFacts(url: string, facts: string[]): Promise<SavedSiteFactsResponse> {
  return requestApiData("/api/fundly/site/facts", isSavedSiteFactsResponse, { method: "POST", body: { url, facts } });
}

export function deleteSiteFact(id: string): Promise<SavedSiteFactsResponse> {
  return requestApiData(`/api/fundly/site/facts/${encodeURIComponent(id)}`, isSavedSiteFactsResponse, { method: "DELETE" });
}
