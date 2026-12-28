"""ADK BasePlugin triggering non-blocking background memory consolidation."""

from __future__ import annotations

from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.plugins.base_plugin import BasePlugin

from travel_concierge.memory.async_memory_manager import (
    AsyncMemoryConsolidationManager,
    get_async_memory_manager,
)


def _extract_recent_session_text(session: Any, max_events: int = 6) -> str:
    """Collect text from the most recent session events for preference extraction."""
    events = getattr(session, "events", None) or []
    fragments: list[str] = []
    for event in events[-max_events:]:
        content = getattr(event, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            text = getattr(part, "text", None)
            if text:
                fragments.append(str(text))
    return "\n".join(fragments)


class AsyncMemoryPlugin(BasePlugin):
    """Offloads long-term memory consolidation to background asyncio tasks."""

    def __init__(
        self,
        *,
        manager: AsyncMemoryConsolidationManager | None = None,
        root_agent_name: str = "voyagecraft_coordinator",
    ) -> None:
        super().__init__(name="voyagecraft_async_memory")
        self._manager = manager or get_async_memory_manager()
        self._root_agent_name = root_agent_name

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> Any:
        """Schedule background consolidation when the root coordinator completes a turn."""
        agent_name = getattr(agent, "name", getattr(callback_context, "agent_name", ""))
        if agent_name != self._root_agent_name:
            return None

        invocation_ctx = getattr(callback_context, "_invocation_context", None)
        session = getattr(invocation_ctx, "session", None)
        memory_service = getattr(invocation_ctx, "memory_service", None)
        traveler_id = getattr(session, "user_id", None) or "default_traveler"
        recent_text = _extract_recent_session_text(session)

        if recent_text or memory_service is not None:
            self._manager.schedule_session_consolidation(
                session=session,
                traveler_id=str(traveler_id),
                recent_text=recent_text,
                memory_service=memory_service,
            )
        return None
