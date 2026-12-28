"""Programmatic ADK Runner factory wiring persistent sessions, memory bank, and tracing."""

from __future__ import annotations

from typing import Any

from google.adk.runners import Runner
from google.genai import types

from travel_concierge.agent import app as default_app
from travel_concierge.config.settings import AppSettings, get_settings
from travel_concierge.memory.async_memory_manager import get_async_memory_manager
from travel_concierge.memory.session_factory import (
    build_memory_service,
    build_session_service,
)
from travel_concierge.observability.tracing import get_tracer

tracer = get_tracer("travel_concierge.runner")


def create_runner(
    *,
    settings: AppSettings | None = None,
    adk_app: Any | None = None,
    session_service: Any | None = None,
    memory_service: Any | None = None,
) -> Runner:
    """Create a configured ADK ``Runner`` with persistent session & memory services."""
    cfg = settings or get_settings()
    resolved_session = session_service or build_session_service(cfg)
    resolved_memory = memory_service or build_memory_service(cfg)
    return Runner(
        app=adk_app or default_app,
        session_service=resolved_session,
        memory_service=resolved_memory,
    )


async def run_conversation_turn(
    runner: Runner,
    *,
    user_id: str,
    session_id: str,
    user_message: str,
) -> dict[str, Any]:
    """Execute one traced user turn and collect final text plus pending HITL requests."""
    with tracer.start_as_current_span(
        "concierge.run_turn",
        attributes={"traveler.id": user_id, "session.id": session_id},
    ) as span:
        app_name = runner.app_name
        existing = await runner.session_service.get_session(
            app_name=app_name, user_id=user_id, session_id=session_id
        )
        if existing is None:
            await runner.session_service.create_session(
                app_name=app_name, user_id=user_id, session_id=session_id
            )

        content = types.Content(
            role="user",
            parts=[types.Part(text=user_message)],
        )
        final_chunks: list[str] = []
        pending_confirmations: list[dict[str, Any]] = []

        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=content,
        ):
            event_content = getattr(event, "content", None)
            parts = getattr(event_content, "parts", None) or []
            for part in parts:
                fn_call = getattr(part, "function_call", None)
                if fn_call and getattr(fn_call, "name", "") == "adk_request_confirmation":
                    pending_confirmations.append(
                        {
                            "call_id": getattr(fn_call, "id", None),
                            "args": dict(getattr(fn_call, "args", {}) or {}),
                            "invocation_id": getattr(event, "invocation_id", None),
                        }
                    )
                text = getattr(part, "text", None)
                if text and event.is_final_response():
                    final_chunks.append(str(text))

        span.set_attribute("concierge.pending_confirmations", len(pending_confirmations))
        return {
            "response_text": "\n".join(final_chunks).strip(),
            "pending_confirmations": pending_confirmations,
        }


async def shutdown_background_tasks() -> None:
    """Flush queued asynchronous memory consolidation tasks cleanly."""
    await get_async_memory_manager().flush()
