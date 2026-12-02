import unittest
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import create_app
from app.models import PosterRenderRequest
from app.services.poster_renderer import FORMATS, RISK_DISCLAIMER, THEMES, _choose_layout, render_poster


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


class PosterRendererTests(unittest.TestCase):
    def test_renders_valid_svg_with_disclaimer(self) -> None:
        result = render_poster(PosterRenderRequest(headline="Small steps build lasting money habits", body="Save a little each week.", cta="Join Fundly"))
        root = ET.fromstring(result.svg)  # well-formed XML
        self.assertTrue(root.tag.endswith("svg"))
        self.assertEqual((result.width, result.height), (1200, 675))
        self.assertIn("Investing involves risk", result.svg)
        self.assertEqual(result.disclaimer, RISK_DISCLAIMER)
        self.assertIn("Small steps build lasting money habits", result.alt_text)

    def test_square_format_dimensions(self) -> None:
        result = render_poster(PosterRenderRequest(headline="Budget first, spend second", format="square", template="tip"))
        self.assertEqual((result.width, result.height), (1080, 1080))

    def test_user_text_is_escaped(self) -> None:
        result = render_poster(PosterRenderRequest(headline='Plan <script>alert(1)</script> & "grow"', body="A & B <b>bold</b>"))
        self.assertNotIn("<script>", result.svg)
        self.assertNotIn("<b>", result.svg)
        ET.fromstring(result.svg)

    def test_unsupported_investment_claims_are_rejected(self) -> None:
        for headline in ("Guaranteed returns every month", "Double your money fast", "Earn 25% returns in a year"):
            with self.assertRaises(ValidationError, msg=headline):
                PosterRenderRequest(headline=headline)
        with self.assertRaises(ValidationError):
            PosterRenderRequest(headline="Plan well", body="This is risk-free")
        with self.assertRaises(ValidationError):
            PosterRenderRequest(headline="Plan well", cta="Get rich quick")

    def test_disclaimer_cannot_be_disabled(self) -> None:
        with self.assertRaises(ValidationError):
            PosterRenderRequest(headline="Plan well", disclaimer=False)  # type: ignore[call-arg]

    def test_maximum_length_text_fits_above_footer_in_every_format(self) -> None:
        long_headline = ("Wealth grows from patient consistent choices " * 4)[:140].strip()
        long_body = ("Learn how regular saving and diversification can support long term goals. " * 4)[:220].strip()
        for fmt, spec in FORMATS.items():
            request = PosterRenderRequest(headline=long_headline, body=long_body, cta="Join Fundly today", format=fmt)
            layout = _choose_layout(request, spec)
            self.assertLessEqual(layout.content_bottom, spec.height - spec.footer_height, fmt)
            ET.fromstring(render_poster(request).svg)

    def test_every_theme_meets_wcag_aa_contrast(self) -> None:
        for name, theme in THEMES.items():
            for background in (theme.bg_start, theme.bg_end):
                self.assertGreaterEqual(_contrast(theme.text, background), 4.5, f"{name} text on {background}")
                self.assertGreaterEqual(_contrast(theme.muted, background), 4.5, f"{name} muted on {background}")
            self.assertGreaterEqual(_contrast(theme.cta_text, theme.accent), 4.5, f"{name} label on accent")


class PosterEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def tearDown(self) -> None:
        self.client.close()

    def test_render_endpoint(self) -> None:
        response = self.client.post("/api/posters/render", json={"headline": "Invest in learning first", "template": "quote", "theme": "midnight"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["theme"], "midnight")
        self.assertTrue(body["svg"].startswith("<svg"))
        self.assertIn("Not financial advice", body["disclaimer"])

    def test_render_endpoint_rejects_bad_requests(self) -> None:
        self.assertEqual(self.client.post("/api/posters/render", json={"headline": "ab"}).status_code, 422)
        self.assertEqual(self.client.post("/api/posters/render", json={"headline": "Guaranteed returns"}).status_code, 422)
        self.assertEqual(self.client.post("/api/posters/render", json={"headline": "Valid headline", "template": "nope"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()


class PosterPolishTests(unittest.TestCase):
    def test_alt_text_has_no_doubled_punctuation(self) -> None:
        result = render_poster(PosterRenderRequest(headline="Small habits add up over time."))
        self.assertNotIn("..", result.alt_text)

    def test_short_content_is_vertically_centred_and_stays_above_footer(self) -> None:
        for fmt, spec in FORMATS.items():
            layout = _choose_layout(PosterRenderRequest(headline="Plan well", format=fmt), spec)
            self.assertGreater(layout.headline_y, spec.margin + 70 + layout.headline_size, fmt)
            self.assertLessEqual(layout.content_bottom, spec.height - spec.footer_height, fmt)


class DashboardPeriodTests(unittest.TestCase):
    def test_period_label_follows_the_current_month(self) -> None:
        from datetime import datetime, timezone

        from app.main import current_period

        self.assertEqual(current_period(datetime(2026, 12, 2, tzinfo=timezone.utc)), "December 2026")
        self.assertEqual(current_period(datetime(2027, 1, 31, tzinfo=timezone.utc)), "January 2027")
