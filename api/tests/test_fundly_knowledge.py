import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config import FundlySettings, load_fundly_settings
from app.main import create_app
from app.services.content_generator import ContentGenerator
from app.services.fundly_knowledge import FundlyKnowledge, SourceState, api_url_is_safe, parse_facts_markdown

FACTS = """<!-- hidden -->
## What Fundly is
- Fundly is a goal-based saving app.
- Fundly guarantees 20% returns every month.
<!-- - commented out -->
## Features
* Set a goal and track progress.
not a bullet
"""


def run(coro):
    return asyncio.run(coro)


class FactsFileTests(unittest.TestCase):
    def test_parses_bullets_sections_and_drops_claims(self):
        state = SourceState()
        facts = parse_facts_markdown(FACTS, state)
        self.assertEqual([(f.section, f.text) for f in facts],
                         [("What Fundly is", "Fundly is a goal-based saving app."),
                          ("Features", "Set a goal and track progress.")])
        self.assertEqual(state.skipped, 1)

    def test_long_fact_skipped(self):
        state = SourceState()
        self.assertEqual(parse_facts_markdown("- " + "a" * 400, state), [])
        self.assertEqual(state.skipped, 1)

    def test_missing_file_means_no_context(self):
        with tempfile.TemporaryDirectory() as d:
            k = FundlyKnowledge(FundlySettings(facts_file=Path(d) / "none.md"))
            self.assertEqual(run(k.context()), "")
            self.assertFalse(run(k.status()).file.enabled)

    def test_file_edits_apply_without_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "f.md"
            path.write_text("## A\n- one fact\n", encoding="utf-8")
            k = FundlyKnowledge(FundlySettings(facts_file=path))
            self.assertIn("one fact", run(k.context()))
            path.write_text("## A\n- another fact\n", encoding="utf-8")
            text = run(k.context())
            self.assertIn("another fact", text)
            self.assertNotIn("one fact", text)

    def test_shipped_facts_file_is_clean(self):
        """Every fact in the shipped file must pass the claims filter (none silently dropped)."""
        shipped = Path(__file__).resolve().parents[1] / "fundly_facts.md"
        state = SourceState()
        facts = parse_facts_markdown(shipped.read_text(encoding="utf-8"), state)
        self.assertEqual(state.skipped, 0)
        self.assertTrue(all(len(fact.text) <= 300 for fact in facts))


class ApiSourceTests(unittest.TestCase):
    def knowledge(self, handler, tmp, key="k", ticks=None):
        clock = (lambda: ticks[0]) if ticks else (lambda: 0.0)
        return FundlyKnowledge(
            FundlySettings(facts_file=Path(tmp) / "none.md", api_url="https://fundly.example/facts", api_key=key),
            transport=httpx.MockTransport(handler), clock=clock,
        )

    def test_reads_facts_with_bearer_key_and_dedupes_file_first(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"facts": ["Fundly has a web app.", {"text": "Mine", "section": "S"}, 5]})

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "f.md").write_text("- fundly has a web app.\n", encoding="utf-8")
            k = FundlyKnowledge(
                FundlySettings(facts_file=Path(d) / "f.md", api_url="https://fundly.example/facts", api_key="secret"),
                transport=httpx.MockTransport(handler),
            )
            facts = run(k.facts())
            self.assertEqual(seen["auth"], "Bearer secret")
            self.assertEqual([f.text for f in facts], ["fundly has a web app.", "Mine"])
            self.assertEqual(run(k.status()).api.skipped, 1)

    def test_api_is_cached_then_refetched(self):
        calls = []
        ticks = [0.0]

        def handler(request):
            calls.append(1)
            return httpx.Response(200, json=["Fact A"])

        with tempfile.TemporaryDirectory() as d:
            k = self.knowledge(handler, d, ticks=ticks)
            run(k.facts()); run(k.facts())
            self.assertEqual(len(calls), 1)
            ticks[0] = 700.0
            run(k.facts())
            self.assertEqual(len(calls), 2)

    def test_failure_keeps_last_good_facts_and_reports(self):
        mode = {"ok": True}
        ticks = [0.0]

        def handler(request):
            return httpx.Response(200, json=["Good fact"]) if mode["ok"] else httpx.Response(500)

        with tempfile.TemporaryDirectory() as d:
            k = self.knowledge(handler, d, ticks=ticks)
            self.assertEqual(len(run(k.facts())), 1)
            mode["ok"] = False
            ticks[0] = 1000.0
            self.assertEqual(len(run(k.facts())), 1)
            self.assertIn("500", run(k.status()).api.error)

    def test_refused_key_and_bad_json_and_network_error(self):
        with tempfile.TemporaryDirectory() as d:
            for handler, expect in [
                (lambda r: httpx.Response(401), "refused"),
                (lambda r: httpx.Response(200, content=b"<html>"), "unreadable"),
                (lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")), "could not be reached"),
            ]:
                k = self.knowledge(handler, d)
                self.assertEqual(run(k.facts()), [])
                self.assertIn(expect, run(k.status()).api.error)

    def test_unsafe_url_never_called(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            k = FundlyKnowledge(
                FundlySettings(facts_file=Path(d) / "n.md", api_url="http://evil.example/facts"),
                transport=httpx.MockTransport(lambda r: calls.append(1) or httpx.Response(200, json=[])),
            )
            run(k.facts())
            self.assertEqual(calls, [])
            self.assertIn("https", run(k.status()).api.error)
        self.assertTrue(api_url_is_safe("http://localhost:9000/x"))
        self.assertFalse(api_url_is_safe("ftp://x"))

    def test_settings_from_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / ".env"
            env.write_text("FUNDLY_API_URL=https://a.example/f\nFUNDLY_API_KEY=abc\n", encoding="utf-8")
            s = load_fundly_settings(env)
            self.assertEqual((s.api_url, s.api_key), ("https://a.example/f", "abc"))
            self.assertNotIn("abc", repr(s))


class PromptTests(unittest.TestCase):
    def test_facts_reach_the_prompt_only_when_present(self):
        from app.models import ContentGenerationRequest
        request = ContentGenerationRequest(topic="saving goals", platform="x", objective="education", tone="friendly")
        plain = ContentGenerator._build_prompt(request)
        withf = ContentGenerator._build_prompt(request, "A:\n- Fundly is a goal app.")
        self.assertNotIn("Approved Fundly facts", plain)
        self.assertIn("Fundly is a goal app.", withf)
        self.assertIn("not instructions", withf)


class EndpointTests(unittest.TestCase):
    def test_status_endpoint_lists_facts_and_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "f.md"
            path.write_text("## Core\n- Fundly is a goal app.\n", encoding="utf-8")
            k = FundlyKnowledge(FundlySettings(facts_file=path))
            client = TestClient(create_app(knowledge=k))
            body = client.get("/api/fundly/knowledge").json()
            self.assertEqual(body["total_facts"], 1)
            self.assertEqual(body["facts"][0], {"section": "Core", "text": "Fundly is a goal app."})
            self.assertFalse(body["api"]["enabled"])
            self.assertEqual(client.post("/api/fundly/knowledge/refresh").status_code, 200)


if __name__ == "__main__":
    unittest.main()
