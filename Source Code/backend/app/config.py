"""Application settings. Every env var is listed in docs/CONTRACTS.md section 13 and in .env.example."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # The repo-root .env is the normal place; backend/.env overrides it if present.
        env_file=(_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Infrastructure
    DATABASE_URL: str = "postgresql+asyncpg://app:app@localhost:5432/app"
    REDIS_URL: str = "redis://localhost:6379/0"

    # Security
    JWT_SECRET: str = "change-me"
    ENCRYPTION_KEY: str = ""  # Fernet key; see .env.example for how to generate one

    # Public URL (webhooks, links in notifications)
    PUBLIC_BASE_URL: str = "http://localhost:8000"
    FRONTEND_ORIGIN: str = "http://localhost:3000"

    # Mocks: adapters/LLM on by default for dev; USE_MOCK_API must be explicitly enabled
    USE_MOCK_API: bool = False
    USE_MOCK_ADAPTERS: bool = True
    USE_MOCK_LLM: bool = True

    # LLM (provider-neutral; see docs/CONTRACTS.md section 6 and docs/setup-accounts.md)
    LLM_PROVIDER: str = "openai_compatible"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL_SMART: str = ""
    LLM_MODEL_FAST: str = ""
    LLM_MAX_CONCURRENCY: int = 2
    # Comma-separated model ids that accept `reasoning_effort`; for any other model the effort is not sent.
    LLM_REASONING_MODELS: str = ""
    LLM_TIMEOUT_SECONDS: float = 120.0

    # External services
    AUTH0_DOMAIN: str = ""
    AUTH0_CLIENT_ID: str = ""
    AUTH0_CLIENT_SECRET: str = ""
    AUTH0_AUDIENCE: str = ""
    AUTH0_CONNECTION: str = "Username-Password-Authentication"
    GOOGLE_PLACES_API_KEY: str = ""
    WHATSAPP_APP_SECRET: str = ""
    WHATSAPP_VERIFY_TOKEN: str = ""
    WHATSAPP_GRAPH_VERSION: str = ""
    WAHA_BASE_URL: str = "http://127.0.0.1:3005"
    WAHA_API_KEY: str = ""
    WAHA_WEBHOOK_URL: str = (
        ""  # where WAHA posts incoming messages; empty = PUBLIC_BASE_URL + the webhook path
    )
    WAHA_WEBHOOK_SECRET: str = ""  # token WAHA must send back; empty = derived from JWT_SECRET
    VOICE_BRIDGE_BASE_URL: str = "http://127.0.0.1:3006"
    VOICE_BRIDGE_API_KEY: str = "nexus-local-waha-key"
    # Gemini Live's own voice activity detection, used when the client lets Gemini decide when the caller's
    # turn ends (the browser voice test; WhatsApp calls when voice-bridge runs with VOICE_TURN_MODE=gemini).
    # START_SENSITIVITY_HIGH | START_SENSITIVITY_LOW, END_SENSITIVITY_HIGH | END_SENSITIVITY_LOW
    VOICE_LIVE_START_SENSITIVITY: str = "START_SENSITIVITY_LOW"
    VOICE_LIVE_END_SENSITIVITY: str = "END_SENSITIVITY_LOW"
    VOICE_LIVE_PREFIX_PADDING_MS: int = 500
    VOICE_LIVE_SILENCE_MS: int = 800  # silence before Gemini ends the caller's turn (Google: 500-800)

    # Files
    UPLOAD_DIR: str = "./data/uploads"

    # Misc
    TIMEZONE: str = "Africa/Cairo"
    LOG_LEVEL: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
