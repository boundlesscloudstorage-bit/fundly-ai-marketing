"""Central application configuration with a repository-relative env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

API_DIR = Path(__file__).resolve().parents[1]
API_ENV_FILE = API_DIR / ".env"
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"


def load_environment(env_file: Path | None = None) -> None:
    """Load the backend env file by absolute path, independent of process cwd."""
    load_dotenv(env_file or API_ENV_FILE, override=False)


@dataclass(frozen=True)
class GeminiSettings:
    api_key: str = field(repr=False)
    model: str = DEFAULT_GEMINI_MODEL
    use_proxy: bool = False


def _first_nonblank(*values: str | None) -> str:
    """Return the first non-empty trimmed setting value."""
    for value in values:
        if value is not None and value.strip():
            return value.strip()
    return ""


def load_gemini_settings(env_file: Path | None = None) -> GeminiSettings:
    """Read Gemini settings from process env first, then the backend env file.

    This reads the file directly rather than depending on another module to have
    already imported `load_dotenv`, and it never mutates the process environment.
    """
    path = env_file or API_ENV_FILE
    file_values = dotenv_values(path)
    api_key = _first_nonblank(os.getenv("GEMINI_API_KEY"), file_values.get("GEMINI_API_KEY"))
    model = _first_nonblank(os.getenv("GEMINI_MODEL"), file_values.get("GEMINI_MODEL")) or DEFAULT_GEMINI_MODEL
    proxy_setting = _first_nonblank(os.getenv("GEMINI_USE_PROXY"), file_values.get("GEMINI_USE_PROXY")).lower()
    return GeminiSettings(
        api_key=api_key,
        model=model or DEFAULT_GEMINI_MODEL,
        use_proxy=proxy_setting in {"1", "true", "yes", "on"},
    )


DEFAULT_X_REDIRECT_URI = "http://localhost:8000/api/x/callback"
DEFAULT_WEB_ORIGIN = "http://localhost:3000"


@dataclass(frozen=True)
class XSettings:
    """X (Twitter) OAuth 2.0 app settings. Secrets never appear in repr or logs."""

    client_id: str = field(default="", repr=False)
    client_secret: str = field(default="", repr=False)
    token_key: str = field(default="", repr=False)
    redirect_uri: str = DEFAULT_X_REDIRECT_URI
    web_origin: str = DEFAULT_WEB_ORIGIN

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.token_key)


def load_x_settings(env_file: Path | None = None) -> XSettings:
    """Read X settings from process env first, then the backend env file."""
    file_values = dotenv_values(env_file or API_ENV_FILE)

    def pick(name: str) -> str:
        return _first_nonblank(os.getenv(name), file_values.get(name))

    return XSettings(
        client_id=pick("X_CLIENT_ID"),
        client_secret=pick("X_CLIENT_SECRET"),
        token_key=pick("X_TOKEN_KEY"),
        redirect_uri=pick("X_REDIRECT_URI") or DEFAULT_X_REDIRECT_URI,
        web_origin=pick("WEB_ORIGIN") or DEFAULT_WEB_ORIGIN,
    )


DEFAULT_FUNDLY_FACTS_FILE = API_DIR / "fundly_facts.md"


@dataclass(frozen=True)
class FundlySettings:
    """Where approved Fundly facts come from. Both sources are optional."""

    facts_file: Path = DEFAULT_FUNDLY_FACTS_FILE
    api_url: str = ""
    api_key: str = field(default="", repr=False)


def load_fundly_settings(env_file: Path | None = None) -> FundlySettings:
    """Read Fundly fact sources from process env first, then the backend env file."""
    file_values = dotenv_values(env_file or API_ENV_FILE)

    def pick(name: str) -> str:
        return _first_nonblank(os.getenv(name), file_values.get(name))

    configured = pick("FUNDLY_FACTS_FILE")
    facts_file = Path(configured).expanduser() if configured else DEFAULT_FUNDLY_FACTS_FILE
    if not facts_file.is_absolute():
        facts_file = API_DIR / facts_file
    return FundlySettings(facts_file=facts_file, api_url=pick("FUNDLY_API_URL"), api_key=pick("FUNDLY_API_KEY"))
