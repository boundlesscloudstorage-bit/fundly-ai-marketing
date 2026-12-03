"""Optional UTM tagging for links to Fundly in X posts. OFF until switched on.

Tags are added at publish time only, so saved drafts stay clean. The tagged text
is what the publish log stores, which is how a signup's utm_content can later be
matched back to the draft that produced it.
"""

from __future__ import annotations

import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.orm import Session

from app.db_models import AppSettingRecord

LINK_TRACKING_KEY = "link_tracking_enabled"
DEFAULT_DOMAINS = ("fundly.uk",)
_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRAILING = ".,;:!?)]}"


def tracked_domains() -> tuple[str, ...]:
    raw = os.getenv("FUNDLY_TRACKED_DOMAINS", "")
    domains = tuple(d.strip().lower().lstrip(".") for d in raw.split(",") if d.strip())
    return domains or DEFAULT_DOMAINS


def _is_tracked(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in tracked_domains())


def slugify(value: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")[:limit].strip("_")
    return slug or "fundly_x"


def tag_links(text: str, campaign: str, content: str) -> str:
    """Add utm_source/medium/campaign/content to Fundly links. Existing utm_* values are never overwritten."""

    def replace(match: re.Match[str]) -> str:
        url = match.group(0)
        trailing = ""
        while url and url[-1] in _TRAILING:
            trailing = url[-1] + trailing
            url = url[:-1]
        parts = urlsplit(url)
        if not _is_tracked(parts.hostname):
            return match.group(0)
        query = parse_qsl(parts.query, keep_blank_values=True)
        present = {key for key, _ in query}
        for key, value in (
            ("utm_source", "x"),
            ("utm_medium", "social"),
            ("utm_campaign", slugify(campaign)),
            ("utm_content", slugify(content, 20)),
        ):
            if key not in present:
                query.append((key, value))
        return urlunsplit(parts._replace(query=urlencode(query))) + trailing

    return _URL.sub(replace, text)


def is_enabled(session: Session) -> bool:
    record = session.get(AppSettingRecord, LINK_TRACKING_KEY)
    return record is not None and record.value == "1"


def set_enabled(session: Session, enabled: bool) -> None:
    with session.begin():
        record = session.get(AppSettingRecord, LINK_TRACKING_KEY)
        if record is None:
            session.add(AppSettingRecord(key=LINK_TRACKING_KEY, value="1" if enabled else "0"))
        else:
            record.value = "1" if enabled else "0"
