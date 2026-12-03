"""Store one poster image per draft so it can be posted to X with the text."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db_models import DraftImageRecord, DraftRecord

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # conservative: X's own limit is not stated on the upload docs page
_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"


class ImageRejected(ValueError):
    """The image cannot be stored; the message is safe to show."""


def sniff_content_type(data: bytes) -> str:
    if data.startswith(_PNG):
        return "image/png"
    if data.startswith(_JPEG):
        return "image/jpeg"
    raise ImageRejected("Only PNG or JPEG images can be attached.")


class DraftImageService:
    def save(self, session: Session, draft_id: str, data_base64: str, alt_text: str) -> DraftImageRecord | None:
        """Attach or replace the draft's image. Returns None when the draft does not exist."""
        with session.begin():
            if session.get(DraftRecord, draft_id) is None:
                return None
            try:
                data = base64.b64decode(data_base64, validate=True)
            except (binascii.Error, ValueError) as error:
                raise ImageRejected("The image data is not valid.") from error
            if not data:
                raise ImageRejected("The image is empty.")
            if len(data) > MAX_IMAGE_BYTES:
                raise ImageRejected(f"The image is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
            content_type = sniff_content_type(data)
            row = session.get(DraftImageRecord, draft_id)
            if row is None:
                row = DraftImageRecord(draft_id=draft_id)
                session.add(row)
            row.content_type = content_type
            row.data = data
            row.alt_text = " ".join(alt_text.split())[:1000]
            row.created_at = datetime.now(timezone.utc)
            return row

    def get(self, session: Session, draft_id: str) -> DraftImageRecord | None:
        with session.begin():
            row = session.get(DraftImageRecord, draft_id)
            if row is not None:
                session.expunge(row)
            return row

    def delete(self, session: Session, draft_id: str) -> bool:
        with session.begin():
            row = session.get(DraftImageRecord, draft_id)
            if row is None:
                return False
            session.delete(row)
            return True
