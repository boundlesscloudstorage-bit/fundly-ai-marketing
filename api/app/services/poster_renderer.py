"""Deterministic, dependency-free SVG poster rendering for Fundly.

Posters are built from fixed branded templates rather than AI image generation,
so colours, layout and the mandatory risk disclaimer are always consistent and
text is never garbled. All user text is XML-escaped before it enters the SVG.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, replace
from xml.sax.saxutils import escape

from app.models import PosterFormat, PosterRenderRequest, PosterResponse, PosterTemplate, PosterTheme

BRAND_NAME = "Fundly"

# Always rendered on every poster; there is intentionally no request option to remove it.
# Review this wording with your compliance adviser (for example against SEC Nigeria
# investment-advertising rules) before publishing.
RISK_DISCLAIMER = (
    "Investing involves risk, including possible loss of capital. "
    "For education only. Not financial advice."
)

FONT_STACK = "'Segoe UI', Inter, Helvetica, Arial, sans-serif"
# Conservative average glyph width as a fraction of font size for bold sans-serif text.
CHAR_WIDTH_RATIO = 0.58
# Regular-weight footer text is narrower than bold headline text.
REGULAR_CHAR_WIDTH_RATIO = 0.52

TEMPLATE_LABELS: dict[PosterTemplate, str] = {
    "quote": "DAILY INSPIRATION",
    "tip": "MONEY TIP",
    "feature": "ON FUNDLY",
    "announcement": "ANNOUNCEMENT",
}


@dataclass(frozen=True)
class Theme:
    bg_start: str
    bg_end: str
    text: str
    muted: str
    accent: str
    cta_text: str


# Placeholder brand palette derived from the dashboard purple. Replace with the
# approved Fundly brand colours once they are confirmed. Every text/background
# pair here is checked for WCAG AA contrast (>= 4.5:1) in the test suite.
THEMES: dict[PosterTheme, Theme] = {
    "violet": Theme("#2B1A63", "#4A2DA6", "#FFFFFF", "#E4DDFB", "#FFD166", "#2B1A63"),
    "midnight": Theme("#0E1124", "#1C2147", "#FFFFFF", "#CFD3EE", "#F5C451", "#0E1124"),
    "sunrise": Theme("#FFF3E2", "#FFE0BD", "#2A1A0C", "#5A3A1E", "#9A3F08", "#FFFFFF"),
}


@dataclass(frozen=True)
class FormatSpec:
    width: int
    height: int
    margin: int
    headline_sizes: tuple[int, ...]
    body_sizes: tuple[int, ...]
    footer_height: int
    disclaimer_size: int


FORMATS: dict[PosterFormat, FormatSpec] = {
    # 16:9, good for in-stream display on X.
    "landscape": FormatSpec(1200, 675, 80, (68, 60, 52, 46, 40, 36), (30, 28, 26, 24, 22), 120, 19),
    # 1:1, works across X, Instagram and LinkedIn.
    "square": FormatSpec(1080, 1080, 88, (84, 74, 64, 56, 48, 42), (36, 32, 30, 28), 140, 21),
}


def _wrap(text: str, size: int, max_width: int, ratio: float = CHAR_WIDTH_RATIO) -> list[str]:
    max_chars = max(1, int(max_width / (size * ratio)))
    return textwrap.wrap(text, width=max_chars, break_long_words=True, break_on_hyphens=False) or [""]


@dataclass(frozen=True)
class _Layout:
    headline_size: int
    headline_lines: list[str]
    body_size: int
    body_lines: list[str]
    headline_y: int
    body_y: int
    cta_y: int
    content_bottom: int


def _layout(request: PosterRenderRequest, spec: FormatSpec, headline_size: int, body_size: int) -> _Layout:
    content_width = spec.width - 2 * spec.margin
    headline_lines = _wrap(request.headline, headline_size, content_width)
    body_lines = _wrap(request.body, body_size, content_width) if request.body else []

    y = spec.margin + 70  # just below the label chip row
    headline_y = y + headline_size
    y = headline_y + round(headline_size * 1.18) * (len(headline_lines) - 1)
    body_y = 0
    if body_lines:
        y += 28
        body_y = y + body_size
        y = body_y + round(body_size * 1.45) * (len(body_lines) - 1)
    cta_y = 0
    if request.cta:
        y += 36
        cta_y = y
        y += 56
    return _Layout(headline_size, headline_lines, body_size if body_lines else 0, body_lines, headline_y, body_y, cta_y, y)


def _choose_layout(request: PosterRenderRequest, spec: FormatSpec) -> _Layout:
    """Pick the best-balanced type sizes whose content still clears the footer.

    Among all fitting size pairs, prefer the largest combined size, weighting the
    body so it does not collapse to an unreadably small size on mobile screens.
    """
    limit = spec.height - spec.footer_height - 10
    body_options = spec.body_sizes if request.body else (0,)
    top = spec.margin + 70
    best: _Layout | None = None
    best_score = -1
    for headline_size in spec.headline_sizes:
        for body_size in body_options:
            layout = _layout(request, spec, headline_size, body_size)
            if layout.content_bottom > limit:
                continue
            score = headline_size + 2 * body_size
            if score > best_score:
                best, best_score = layout, score
    chosen = best or _layout(request, spec, spec.headline_sizes[-1], body_options[-1])
    return _centre(chosen, top, limit)


def _centre(layout: _Layout, top: int, limit: int) -> _Layout:
    """Shift short content down so it is balanced between the header and footer."""
    slack = limit - layout.content_bottom
    shift = max(0, min(slack // 2, 120))
    if shift == 0:
        return layout
    return replace(
        layout,
        headline_y=layout.headline_y + shift,
        body_y=layout.body_y + shift if layout.body_lines else 0,
        cta_y=layout.cta_y + shift if layout.cta_y else 0,
        content_bottom=layout.content_bottom + shift,
    )


def _tspans(lines: list[str], x: int, y: int, line_height: int) -> str:
    return "".join(
        f'<tspan x="{x}" y="{y + index * line_height}">{escape(line)}</tspan>' for index, line in enumerate(lines)
    )


def render_poster(request: PosterRenderRequest) -> PosterResponse:
    spec = FORMATS[request.format]
    theme = THEMES[request.theme]
    layout = _choose_layout(request, spec)
    width, height, margin = spec.width, spec.height, spec.margin
    content_width = width - 2 * margin

    label = TEMPLATE_LABELS[request.template]
    chip_width = round(len(label) * 16 + 44)
    footer_top = height - spec.footer_height
    disclaimer_lines = _wrap(RISK_DISCLAIMER, spec.disclaimer_size, content_width, REGULAR_CHAR_WIDTH_RATIO)
    disclaimer_line_height = round(spec.disclaimer_size * 1.5)
    disclaimer_y = footer_top + 44

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="poster-title poster-desc">',
        f'<title id="poster-title">{escape(BRAND_NAME)} {escape(label.title())} poster</title>',
        f'<desc id="poster-desc">{escape(_alt_text(request))}</desc>',
        "<defs>"
        f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{theme.bg_start}"/><stop offset="1" stop-color="{theme.bg_end}"/></linearGradient>'
        "</defs>",
        f'<rect width="{width}" height="{height}" fill="url(#bg)"/>',
        # Decorative shapes sit behind text and keep text on a low-detail area.
        f'<circle cx="{width - 70}" cy="{round(height * 0.18)}" r="{round(height * 0.34)}" fill="{theme.accent}" fill-opacity="0.10"/>',
        f'<circle cx="{width - 190}" cy="{round(height * 0.62)}" r="{round(height * 0.16)}" fill="{theme.accent}" fill-opacity="0.07"/>',
        f'<rect x="{margin}" y="{margin - 12}" width="{chip_width}" height="46" rx="23" fill="{theme.accent}"/>',
        f'<text x="{margin + 22}" y="{margin + 19}" font-family="{FONT_STACK}" font-size="20" font-weight="800" letter-spacing="2" fill="{theme.cta_text}">{escape(label)}</text>',
        f'<text x="{width - margin}" y="{margin + 20}" text-anchor="end" font-family="{FONT_STACK}" font-size="30" font-weight="800" fill="{theme.text}">{escape(BRAND_NAME.lower())}</text>',
        f'<text font-family="{FONT_STACK}" font-size="{layout.headline_size}" font-weight="800" fill="{theme.text}">'
        f"{_tspans(layout.headline_lines, margin, layout.headline_y, round(layout.headline_size * 1.18))}</text>",
    ]
    if layout.body_lines:
        parts.append(
            f'<text font-family="{FONT_STACK}" font-size="{layout.body_size}" font-weight="500" fill="{theme.muted}">'
            f"{_tspans(layout.body_lines, margin, layout.body_y, round(layout.body_size * 1.45))}</text>"
        )
    if request.cta:
        cta_width = round(len(request.cta) * 15.5 + 56)
        parts.append(
            f'<rect x="{margin}" y="{layout.cta_y}" width="{cta_width}" height="56" rx="28" fill="{theme.accent}"/>'
            f'<text x="{margin + 28}" y="{layout.cta_y + 36}" font-family="{FONT_STACK}" font-size="26" font-weight="800" fill="{theme.cta_text}">{escape(request.cta)}</text>'
        )
    parts.append(f'<line x1="{margin}" y1="{footer_top}" x2="{width - margin}" y2="{footer_top}" stroke="{theme.muted}" stroke-opacity="0.45" stroke-width="1.5"/>')
    parts.append(
        f'<text font-family="{FONT_STACK}" font-size="{spec.disclaimer_size}" fill="{theme.muted}">'
        f"{_tspans(disclaimer_lines, margin, disclaimer_y, disclaimer_line_height)}</text>"
    )
    parts.append("</svg>")

    return PosterResponse(
        template=request.template,
        format=request.format,
        theme=request.theme,
        width=width,
        height=height,
        svg="".join(parts),
        alt_text=_alt_text(request),
        disclaimer=RISK_DISCLAIMER,
    )


def _alt_text(request: PosterRenderRequest) -> str:
    headline = request.headline.rstrip(".!?… ")
    pieces = [f"{BRAND_NAME} {TEMPLATE_LABELS[request.template].title()} poster: {headline}."]
    if request.body:
        pieces.append(request.body)
    if request.cta:
        pieces.append(f"Call to action: {request.cta}.")
    pieces.append(RISK_DISCLAIMER)
    return " ".join(pieces)[:900]
