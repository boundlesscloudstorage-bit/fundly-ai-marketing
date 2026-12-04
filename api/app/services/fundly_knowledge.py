"""Approved Fundly facts for the writer: a facts file you edit, plus an optional Fundly API.

Both sources are optional. With neither configured the writer behaves as before.
Facts are treated as reference data, never as instructions, and every fact that
sounds like a guaranteed outcome is dropped before it reaches the prompt.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import FundlySettings, load_fundly_settings
from app.models import _reject_unsupported_claims

MAX_FACT_CHARS = 300
MAX_FACTS = 60
MAX_CONTEXT_CHARS = 4000
API_TIMEOUT_SECONDS = 5.0
API_CACHE_SECONDS = 600
MAX_API_BYTES = 200_000
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass(frozen=True)
class Fact:
    text: str
    section: str = "General"


@dataclass
class SourceState:
    enabled: bool = False
    facts: int = 0
    skipped: int = 0
    error: str = ""
    refreshed_at: float | None = None


@dataclass
class KnowledgeStatus:
    file: SourceState = field(default_factory=SourceState)
    saved: SourceState = field(default_factory=SourceState)
    api: SourceState = field(default_factory=SourceState)
    file_path: str = ""


def _clean(text: str) -> str:
    return " ".join(str(text).split())


def _accept(text: str, section: str, out: list[Fact], state: SourceState) -> None:
    cleaned = _clean(text)
    if not cleaned:
        return
    if len(cleaned) > MAX_FACT_CHARS or len(out) >= MAX_FACTS:
        state.skipped += 1
        return
    try:
        _reject_unsupported_claims(cleaned, "fact")
    except ValueError:
        state.skipped += 1
        return
    out.append(Fact(cleaned, _clean(section)[:60] or "General"))


def parse_facts_markdown(text: str, state: SourceState) -> list[Fact]:
    """Bullet lines (- or *) are facts; the nearest heading is their section."""
    facts: list[Fact] = []
    section = "General"
    for raw in _COMMENT.sub("", text).splitlines():
        line = raw.strip()
        if line.startswith("#"):
            section = line.lstrip("#").strip() or section
        elif line[:2] in {"- ", "* "}:
            _accept(line[2:], section, facts, state)
    return facts


def parse_api_payload(payload: Any, state: SourceState) -> list[Fact]:
    """Accept {"facts": [...]} or a bare list; items are strings or {"text", "section"}."""
    items = payload.get("facts") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise ValueError("The Fundly API did not return a facts list")
    facts: list[Fact] = []
    for item in items:
        if isinstance(item, str):
            _accept(item, "From Fundly", facts, state)
        elif isinstance(item, dict) and isinstance(item.get("text"), str):
            section = item.get("section")
            _accept(item["text"], section if isinstance(section, str) else "From Fundly", facts, state)
        else:
            state.skipped += 1
    return facts


def api_url_is_safe(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname:
        return True
    return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}


class FundlyKnowledge:
    def __init__(
        self,
        settings: FundlySettings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock=time.monotonic,
    ) -> None:
        self._settings = settings or load_fundly_settings()
        self._transport = transport
        self._clock = clock
        self._api_facts: list[Fact] = []
        self._api_fetched_at: float | None = None
        self._status = KnowledgeStatus(file_path=str(self._settings.facts_file))
        self._lock = asyncio.Lock()
        self._saved_provider = None

    def set_saved_provider(self, provider) -> None:
        """provider() returns the facts a person approved from the website (kept in the database)."""
        self._saved_provider = provider

    def _read_saved(self) -> list[Fact]:
        state = SourceState(enabled=self._saved_provider is not None)
        facts: list[Fact] = []
        if self._saved_provider is not None:
            try:
                facts = list(self._saved_provider())
            except Exception:  # the database being briefly unavailable must never stop the writer
                state.error = "The saved website facts could not be read."
        state.facts = len(facts)
        state.refreshed_at = time.time()
        self._status.saved = state
        return facts

    # -- file -----------------------------------------------------------
    def _read_file(self) -> list[Fact]:
        state = SourceState(enabled=self._settings.facts_file.is_file())
        facts: list[Fact] = []
        if state.enabled:
            try:
                facts = parse_facts_markdown(self._settings.facts_file.read_text(encoding="utf-8"), state)
            except (OSError, UnicodeDecodeError):
                state.error = "The facts file could not be read."
                facts = []
        state.facts = len(facts)
        state.refreshed_at = time.time()
        self._status.file = state
        return facts

    # -- api ------------------------------------------------------------
    async def _refresh_api(self, force: bool = False) -> None:
        url = self._settings.api_url
        state = self._status.api
        state.enabled = bool(url)
        if not url:
            return
        if not api_url_is_safe(url):
            state.error = "FUNDLY_API_URL must start with https:// (or http://localhost)."
            return
        now = self._clock()
        if not force and self._api_fetched_at is not None and now - self._api_fetched_at < API_CACHE_SECONDS:
            return
        headers = {"Accept": "application/json"}
        if self._settings.api_key:
            headers["Authorization"] = f"Bearer {self._settings.api_key}"
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=API_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False
            ) as client:
                response = await client.get(url, headers=headers)
            if response.status_code in (401, 403):
                raise ValueError("The Fundly API refused the key.")
            if response.is_error:
                raise ValueError(f"The Fundly API answered {response.status_code}.")
            if len(response.content) > MAX_API_BYTES:
                raise ValueError("The Fundly API response was too large.")
            fresh = SourceState(enabled=True)
            facts = parse_api_payload(response.json(), fresh)
            fresh.facts = len(facts)
            fresh.refreshed_at = time.time()
            self._api_facts = facts
            self._status.api = fresh
        except ValueError as error:  # includes JSON decode errors
            state.error = str(error) if str(error).startswith("The Fundly API") else "The Fundly API sent something unreadable."
        except httpx.HTTPError:
            state.error = "The Fundly API could not be reached."
        self._api_fetched_at = now  # failures also wait out the cache window; last good facts stay in use

    # -- public ---------------------------------------------------------
    async def facts(self, force: bool = False) -> list[Fact]:
        async with self._lock:
            file_facts = self._read_file()
            saved_facts = self._read_saved()
            await self._refresh_api(force)
            seen: set[str] = set()
            merged: list[Fact] = []
            for fact in [*file_facts, *saved_facts, *self._api_facts]:  # your own file wins on duplicates
                key = fact.text.lower()
                if key not in seen:
                    seen.add(key)
                    merged.append(fact)
            return merged

    async def context(self) -> str:
        """A prompt block of approved facts, or '' when there are none."""
        facts = await self.facts()
        if not facts:
            return ""
        grouped: dict[str, list[str]] = {}
        for fact in facts:
            grouped.setdefault(fact.section, []).append(fact.text)
        lines: list[str] = []
        for section, texts in grouped.items():
            lines.append(f"{section}:")
            lines.extend(f"- {text}" for text in texts)
        return "\n".join(lines)[:MAX_CONTEXT_CHARS]

    async def status(self, refresh: bool = False) -> KnowledgeStatus:
        await self.facts(force=refresh)
        return self._status
