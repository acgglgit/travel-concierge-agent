"""Asynchronous background memory consolidation manager.

Offloads expensive memory extraction, PII scrubbing, preference vector upserts,
and ADK ``memory_service.add_session_to_memory(session)`` calls to non-blocking
``asyncio.Task`` workers so user-facing responses return immediately without UI
blocking. Background spans are linked to the triggering OpenTelemetry request
span via explicit OTel Span Links.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from travel_concierge.memory.vector_store import (
    PersistentPreferenceVectorStore,
    get_preference_store,
)
from travel_concierge.observability.logging_config import (
    get_structured_logger,
    log_structured_event,
)
from travel_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from travel_concierge.observability.tracing import (
    build_span_link,
    get_current_span_context,
    get_tracer,
)

logger = get_structured_logger(__name__)
tracer = get_tracer("travel_concierge.memory.async")

_PREFERENCE_CUES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("seating", re.compile(r"\b(aisle seat|window seat|extra legroom|nonstop only)\b", re.I)),
    ("dietary", re.compile(r"\b(vegan|vegetarian|gluten[- ]free|halal|kosher|nut allergy)\b", re.I)),
    (
        "accessibility",
        re.compile(r"\b(wheelchair|step[- ]free|accessible room|ground floor)\b", re.I),
    ),
    ("lodging", re.compile(r"\b(quiet room|boutique hotel|eco[- ]certified|free breakfast)\b", re.I)),
    ("pace", re.compile(r"\b(relaxed pace|slow travel|packed itinerary|kid[- ]friendly)\b", re.I)),
)


class AsyncMemoryConsolidationManager:
    """Schedules non-blocking background memory extraction and session ingestion tasks."""

    def __init__(
        self,
        *,
        preference_store: PersistentPreferenceVectorStore | None = None,
        redactor: PIIRedactor | None = None,
        max_retries: int = 2,
    ) -> None:
        self._preference_store = preference_store or get_preference_store()
        self._redactor = redactor or get_pii_redactor()
        self._max_retries = max_retries
        self._pending_tasks: set[asyncio.Task[None]] = set()
        self.completed_jobs: int = 0
        self.failed_jobs: int = 0

    def extract_preference_facts(self, text: str) -> list[tuple[str, str]]:
        """Extract PII-redacted durable preference facts from conversation text."""
        scrubbed = self._redactor.redact_text(text)
        findings: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for category, pattern in _PREFERENCE_CUES:
            for match in pattern.finditer(scrubbed):
                note = f"Traveler prefers {match.group(1).lower()}."
                key = (category, note)
                if key not in seen:
                    seen.add(key)
                    findings.append(key)
        return findings

    def schedule_session_consolidation(
        self,
        *,
        session: Any | None,
        traveler_id: str,
        recent_text: str,
        memory_service: Any | None = None,
    ) -> asyncio.Task[None]:
        """Fire-and-forget a background asyncio task to consolidate session memories.

        Returns immediately with the scheduled ``asyncio.Task`` so the caller never
        blocks the conversational turn.
        """
        parent_span_ctx = get_current_span_context()
        task = asyncio.create_task(
            self._consolidate_worker(
                session=session,
                traveler_id=traveler_id,
                recent_text=recent_text,
                memory_service=memory_service,
                parent_span_ctx=parent_span_ctx,
            ),
            name=f"memory-consolidate-{traveler_id}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def _consolidate_worker(
        self,
        *,
        session: Any | None,
        traveler_id: str,
        recent_text: str,
        memory_service: Any | None,
        parent_span_ctx: Any | None,
    ) -> None:
        links = build_span_link(parent_span_ctx)
        with tracer.start_as_current_span(
            "memory.consolidate_async",
            attributes={"traveler.id": traveler_id},
            links=links,
        ) as span:
            try:
                facts = self.extract_preference_facts(recent_text)
                for category, note in facts:
                    await asyncio.to_thread(
                        self._preference_store.upsert_preference,
                        traveler_id=traveler_id,
                        category=category,
                        note=note,
                    )

                ingested_session = False
                if memory_service is not None and session is not None:
                    for attempt in range(1, self._max_retries + 2):
                        try:
                            await memory_service.add_session_to_memory(session)
                            ingested_session = True
                            break
                        except Exception as exc:  # noqa: BLE001
                            if attempt > self._max_retries:
                                raise exc
                            await asyncio.sleep(0.05 * attempt)

                span.set_attribute("memory.facts_persisted", len(facts))
                span.set_attribute("memory.session_ingested", ingested_session)
                self.completed_jobs += 1

                log_structured_event(
                    logger,
                    event_type="async_memory_consolidated",
                    message="Completed background memory consolidation without blocking UI.",
                    traveler_id=traveler_id,
                    facts_persisted=len(facts),
                    session_ingested=ingested_session,
                )
            except Exception as exc:  # noqa: BLE001
                self.failed_jobs += 1
                span.record_exception(exc)
                log_structured_event(
                    logger,
                    level=logging.ERROR,
                    event_type="async_memory_consolidation_failed",
                    message="Background memory consolidation encountered an error.",
                    traveler_id=traveler_id,
                    error=str(exc),
                )

    @property
    def pending_count(self) -> int:
        """Number of currently in-flight background memory consolidation tasks."""
        return len(self._pending_tasks)

    async def flush(self) -> None:
        """Await completion of all currently queued background tasks (for clean shutdown/tests)."""
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=True)


_DEFAULT_MANAGER: AsyncMemoryConsolidationManager | None = None


def get_async_memory_manager() -> AsyncMemoryConsolidationManager:
    """Return the shared background memory consolidation manager."""
    global _DEFAULT_MANAGER
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = AsyncMemoryConsolidationManager()
    return _DEFAULT_MANAGER
