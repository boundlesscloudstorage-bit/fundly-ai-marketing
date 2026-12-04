"""Facts learned from the website that a person has read and approved.

They are stored in the database (so they survive deploys and can be edited from the dashboard) and are
used by the writer exactly like the facts file. Every fact is checked again on the server before saving.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db_models import SiteFactRecord
from app.models import _reject_unsupported_claims

MAX_FACT_CHARS = 300
MAX_SAVED = 40
SECTION = "From your website"


def clean_fact(text: str) -> str | None:
    """A tidy, short, claim-free fact, or None when it should be dropped."""
    cleaned = " ".join(str(text).split())
    if not cleaned or len(cleaned) > MAX_FACT_CHARS:
        return None
    try:
        _reject_unsupported_claims(cleaned, "fact")
    except ValueError:
        return None
    return cleaned


def list_facts(session: Session) -> list[SiteFactRecord]:
    with session.begin():
        return list(session.scalars(select(SiteFactRecord).order_by(SiteFactRecord.created_at, SiteFactRecord.id)).all())


def add_facts(session: Session, source_url: str, texts: list[str]) -> tuple[list[SiteFactRecord], int]:
    """Save approved facts. Returns (the saved list, how many were skipped as unsafe, duplicate or over the limit)."""
    skipped = 0
    with session.begin():
        existing = {record.text.lower() for record in session.scalars(select(SiteFactRecord)).all()}
        total = len(existing)
        for text in texts:
            cleaned = clean_fact(text)
            if cleaned is None or cleaned.lower() in existing or total >= MAX_SAVED:
                skipped += 1
                continue
            session.add(
                SiteFactRecord(id=str(uuid4()), text=cleaned, source_url=source_url[:500], created_at=datetime.now(timezone.utc))
            )
            existing.add(cleaned.lower())
            total += 1
    return list_facts(session), skipped


def delete_fact(session: Session, fact_id: str) -> bool:
    with session.begin():
        record = session.get(SiteFactRecord, fact_id)
        if record is None:
            return False
        session.delete(record)
        return True
