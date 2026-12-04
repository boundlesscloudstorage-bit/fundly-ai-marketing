"""Read one public web page safely, so the writer can learn real facts about the brand.

Safety rules, because the address comes from a form and the page comes from the internet:
* https only, no embedded passwords, standard port, and the address must resolve to public internet
  addresses only (never localhost, private networks or cloud metadata addresses),
* redirects are followed by hand, at most three, and each hop is checked again,
* a short timeout and a size limit,
* only readable text is kept; scripts and styles are thrown away,
* the text is treated as untrusted data later on: it only ever produces proposals that a person approves.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

MAX_BYTES = 500_000
MAX_TEXT_CHARS = 12_000
MIN_TEXT_CHARS = 200
TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 3
USER_AGENT = "FundlyAIMarketingAgent/1.0 (reads your own site to suggest facts)"


class SiteReadError(Exception):
    """A problem reading the page, with a plain message and the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class PageText:
    url: str
    title: str
    text: str


async def default_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, 443, type=0)
    except OSError as exc:
        raise SiteReadError("That address could not be found. Check the spelling.", 400) from exc
    return sorted({info[4][0] for info in infos})


def _is_public(address: str) -> bool:
    try:
        return ipaddress.ip_address(address.split("%")[0]).is_global
    except ValueError:
        return False


async def validate_public_url(url: str, resolver=default_resolver) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme != "https":
        raise SiteReadError("Use an address that starts with https://", 400)
    if not parsed.hostname:
        raise SiteReadError("That does not look like a web address.", 400)
    if parsed.username or parsed.password:
        raise SiteReadError("The address must not contain a username or password.", 400)
    try:
        port = parsed.port
    except ValueError as exc:
        raise SiteReadError("That does not look like a web address.", 400) from exc
    if port not in (None, 443):
        raise SiteReadError("Only the standard https port is allowed.", 400)
    host = parsed.hostname
    if host.lower() == "localhost" or host.lower().endswith((".local", ".internal")):
        raise SiteReadError("That address is not a public website.", 400)
    addresses = await resolver(host)
    if not addresses or not all(_is_public(address) for address in addresses):
        raise SiteReadError("That address is not a public website.", 400)
    return parsed._replace(fragment="").geturl()


_SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "head"}
_BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "tr", "ul", "ol", "header", "footer", "nav", "main"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self.description = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            data = {name: value or "" for name, value in attrs}
            if data.get("name", "").lower() == "description" or data.get("property", "").lower() == "og:description":
                self.description = self.description or data.get("content", "")
        if tag in _SKIP and tag != "head":
            self._skip += 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP and tag != "head" and self._skip:
            self._skip -= 1
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """Return (title, readable text) with scripts and styles removed, whitespace tidied and length capped."""
    extractor = _TextExtractor()
    try:
        extractor.feed(html)
        extractor.close()
    except Exception:  # malformed markup: use what was gathered
        pass
    lines: list[str] = []
    previous = ""
    for raw in "".join(extractor.parts).splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if line and line != previous:
            lines.append(line)
            previous = line
    title = re.sub(r"\s+", " ", extractor.title).strip()
    description = re.sub(r"\s+", " ", extractor.description).strip()
    head = [part for part in (title, description) if part]
    text = "\n".join([*head, *lines])[:MAX_TEXT_CHARS]
    return title, text


class SiteReader:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, resolver=default_resolver) -> None:
        self._transport = transport
        self._resolver = resolver

    async def read(self, url: str) -> PageText:
        current = await validate_public_url(url, self._resolver)
        for _ in range(MAX_REDIRECTS + 1):
            try:
                async with httpx.AsyncClient(
                    transport=self._transport,
                    timeout=TIMEOUT_SECONDS,
                    follow_redirects=False,
                    trust_env=False,
                    headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9"},
                ) as client:
                    async with client.stream("GET", current) as response:
                        if response.is_redirect:
                            location = response.headers.get("location", "")
                            if not location:
                                raise SiteReadError("The site sent a broken redirect.", 502)
                            current = await validate_public_url(urljoin(current, location), self._resolver)
                            continue
                        if response.status_code >= 400:
                            raise SiteReadError(f"The site answered with error {response.status_code}.", 502)
                        kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
                        if kind not in ("text/html", "text/plain", "application/xhtml+xml"):
                            raise SiteReadError("That address is not a normal web page.", 422)
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body) >= MAX_BYTES:
                                break
                        encoding = response.charset_encoding or "utf-8"
            except SiteReadError:
                raise
            except httpx.TimeoutException as exc:
                raise SiteReadError("The site took too long to answer.", 504) from exc
            except httpx.HTTPError as exc:
                raise SiteReadError("The site could not be reached.", 502) from exc
            try:
                html = bytes(body[:MAX_BYTES]).decode(encoding, errors="replace")
            except LookupError:
                html = bytes(body[:MAX_BYTES]).decode("utf-8", errors="replace")
            title, text = html_to_text(html)
            if len(text) < MIN_TEXT_CHARS:
                raise SiteReadError(
                    "The page has almost no readable text (it may be built with JavaScript). "
                    "Try another page, or add facts by hand.",
                    422,
                )
            return PageText(url=current, title=title[:200], text=text)
        raise SiteReadError("The address redirected too many times.", 502)
