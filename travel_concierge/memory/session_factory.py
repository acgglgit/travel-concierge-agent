"""Factory functions wiring persistent ADK session and memory bank services.

Supports:
- **Cloud Production (`vertex_ai`)**: ``VertexAiSessionService`` + ``VertexAiMemoryBankService``
  backed by Vertex AI Agent Engine.
- **Local Persistent Database (`sqlite`)**: ``DatabaseSessionService`` backed by
  async SQLite (``sqlite+aiosqlite:///...``) or Cloud SQL PostgreSQL (``postgresql+asyncpg://...``).
- **Ephemeral Test Mode (`in_memory`)**: ``InMemorySessionService`` + ``InMemoryMemoryService``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from travel_concierge.config.settings import AppSettings, get_settings
from travel_concierge.observability.logging_config import (
    get_structured_logger,
    log_structured_event,
)

logger = get_structured_logger(__name__)


def build_session_service(settings: AppSettings | None = None) -> Any:
    """Instantiate the configured ADK persistent session service."""
    cfg = settings or get_settings()

    if cfg.session_backend == "vertex_ai":
        if not (cfg.gcp_project_id and cfg.vertex_agent_engine_id):
            raise ValueError(
                "SESSION_BACKEND=vertex_ai requires GOOGLE_CLOUD_PROJECT and VERTEX_AGENT_ENGINE_ID."
            )
        from google.adk.sessions import VertexAiSessionService

        log_structured_event(
            logger,
            event_type="session_service_init",
            message="Initialized VertexAiSessionService for persistent cloud sessions.",
            backend="vertex_ai",
            location=cfg.gcp_location,
        )
        return VertexAiSessionService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.vertex_agent_engine_id,
        )

    if cfg.session_backend == "sqlite":
        from google.adk.sessions import DatabaseSessionService

        # Ensure parent directory exists for relative sqlite file URLs.
        marker = ":///"
        if marker in cfg.session_db_url and ":memory:" not in cfg.session_db_url:
            db_file = cfg.session_db_url.split(marker, maxsplit=1)[1]
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)

        log_structured_event(
            logger,
            event_type="session_service_init",
            message="Initialized DatabaseSessionService for persistent relational session storage.",
            backend="database",
            db_driver=cfg.session_db_url.split("://", maxsplit=1)[0],
        )
        return DatabaseSessionService(db_url=cfg.session_db_url)

    from google.adk.sessions import InMemorySessionService

    log_structured_event(
        logger,
        event_type="session_service_init",
        message="Initialized InMemorySessionService for ephemeral session execution.",
        backend="in_memory",
    )
    return InMemorySessionService()


def build_memory_service(settings: AppSettings | None = None) -> Any:
    """Instantiate the configured ADK long-term memory service (Vertex AI Memory Bank or local)."""
    cfg = settings or get_settings()

    if cfg.session_backend == "vertex_ai" and cfg.gcp_project_id and cfg.vertex_agent_engine_id:
        from google.adk.memory import VertexAiMemoryBankService

        log_structured_event(
            logger,
            event_type="memory_service_init",
            message="Initialized VertexAiMemoryBankService for managed long-term memory.",
            backend="vertex_ai_memory_bank",
            location=cfg.gcp_location,
        )
        return VertexAiMemoryBankService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.vertex_agent_engine_id,
        )

    from google.adk.memory import InMemoryMemoryService

    log_structured_event(
        logger,
        event_type="memory_service_init",
        message="Initialized InMemoryMemoryService paired with PersistentPreferenceVectorStore.",
        backend="in_memory_plus_sqlite_vector_store",
    )
    return InMemoryMemoryService()
