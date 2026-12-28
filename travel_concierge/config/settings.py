"""Centralized application settings loaded strictly from environment variables.

No credentials, project IDs, or API keys are hardcoded in source control.
Sensitive values are resolved at runtime through ``SecretManagerProvider``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Parse boolean environment flags safely."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AppSettings:
    """Immutable runtime configuration for VoyageCraft Travel Concierge."""

    app_env: str = "development"
    app_name: str = "voyagecraft_travel_concierge"
    log_level: str = "INFO"

    # Google Cloud / Vertex AI
    use_vertex_ai: bool = False
    gcp_project_id: str = ""
    gcp_location: str = "us-central1"

    # Secret Manager
    use_secret_manager: bool = False
    gemini_api_key_secret_name: str = "voyagecraft-gemini-api-key"
    travel_partner_key_secret_name: str = "voyagecraft-travel-partner-key"

    # Strategic model routing tiers
    model_fast: str = "gemini-2.5-flash"
    model_reasoning: str = "gemini-2.5-pro"
    model_critic: str = "gemini-2.5-pro"

    # Persistence & memory backends
    session_backend: str = "sqlite"
    session_db_url: str = "sqlite+aiosqlite:///./data/voyagecraft_sessions.db"
    preference_store_db_path: str = "./data/voyagecraft_preferences.db"
    vertex_agent_engine_id: str = ""

    # Context compaction & caching
    compaction_interval: int = 4
    compaction_overlap_size: int = 1
    compaction_max_history_tokens: int = 6000
    context_cache_min_tokens: int = 2048
    context_cache_ttl_seconds: int = 600
    context_cache_intervals: int = 5

    # Policy guardrails & DLP
    max_single_booking_usd: float = 3500.0
    enable_model_armor: bool = False
    model_armor_template_id: str = "voyagecraft-guardrails"
    enable_cloud_dlp: bool = False

    # OpenTelemetry distributed tracing
    enable_otel_tracing: bool = True
    otel_service_name: str = "voyagecraft-travel-concierge"
    otel_exporter_otlp_endpoint: str = ""
    enable_cloud_trace: bool = False

    @classmethod
    def from_env(cls) -> AppSettings:
        """Construct ``AppSettings`` from process environment variables."""
        return cls(
            app_env=os.getenv("APP_ENV", "development"),
            app_name=os.getenv("APP_NAME", "voyagecraft_travel_concierge"),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            use_vertex_ai=_parse_bool(os.getenv("GOOGLE_GENAI_USE_VERTEXAI"), False),
            gcp_project_id=os.getenv("GOOGLE_CLOUD_PROJECT", ""),
            gcp_location=os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1"),
            use_secret_manager=_parse_bool(os.getenv("USE_SECRET_MANAGER"), False),
            gemini_api_key_secret_name=os.getenv(
                "GEMINI_API_KEY_SECRET_NAME", "voyagecraft-gemini-api-key"
            ),
            travel_partner_key_secret_name=os.getenv(
                "TRAVEL_PARTNER_KEY_SECRET_NAME", "voyagecraft-travel-partner-key"
            ),
            model_fast=os.getenv("MODEL_FAST", "gemini-2.5-flash"),
            model_reasoning=os.getenv("MODEL_REASONING", "gemini-2.5-pro"),
            model_critic=os.getenv("MODEL_CRITIC", "gemini-2.5-pro"),
            session_backend=os.getenv("SESSION_BACKEND", "sqlite").lower(),
            session_db_url=os.getenv(
                "SESSION_DB_URL", "sqlite+aiosqlite:///./data/voyagecraft_sessions.db"
            ),
            preference_store_db_path=os.getenv(
                "PREFERENCE_STORE_DB_PATH", "./data/voyagecraft_preferences.db"
            ),
            vertex_agent_engine_id=os.getenv("VERTEX_AGENT_ENGINE_ID", ""),
            compaction_interval=int(os.getenv("COMPACTION_INTERVAL", "4")),
            compaction_overlap_size=int(os.getenv("COMPACTION_OVERLAP_SIZE", "1")),
            compaction_max_history_tokens=int(
                os.getenv("COMPACTION_MAX_HISTORY_TOKENS", "6000")
            ),
            context_cache_min_tokens=int(os.getenv("CONTEXT_CACHE_MIN_TOKENS", "2048")),
            context_cache_ttl_seconds=int(os.getenv("CONTEXT_CACHE_TTL_SECONDS", "600")),
            context_cache_intervals=int(os.getenv("CONTEXT_CACHE_INTERVALS", "5")),
            max_single_booking_usd=float(os.getenv("MAX_SINGLE_BOOKING_USD", "3500.0")),
            enable_model_armor=_parse_bool(os.getenv("ENABLE_MODEL_ARMOR"), False),
            model_armor_template_id=os.getenv(
                "MODEL_ARMOR_TEMPLATE_ID", "voyagecraft-guardrails"
            ),
            enable_cloud_dlp=_parse_bool(os.getenv("ENABLE_CLOUD_DLP"), False),
            enable_otel_tracing=_parse_bool(os.getenv("ENABLE_OTEL_TRACING"), True),
            otel_service_name=os.getenv(
                "OTEL_SERVICE_NAME", "voyagecraft-travel-concierge"
            ),
            otel_exporter_otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""),
            enable_cloud_trace=_parse_bool(os.getenv("ENABLE_CLOUD_TRACE"), False),
        )


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached process settings."""
    return AppSettings.from_env()
