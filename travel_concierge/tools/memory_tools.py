"""Long-term traveler preference tools backed by PersistentPreferenceVectorStore.

All notes pass through active PII redaction before being embedded and stored
in SQLite so sensitive personal identifiers never enter long-term memory.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from travel_concierge.memory.vector_store import get_preference_store
from travel_concierge.observability.tracing import get_tracer
from travel_concierge.schemas.models import (
    PreferenceNoteInput,
    PreferenceRetrievalInput,
    ToolErrorResponse,
)

tracer = get_tracer("travel_concierge.tools.memory")


def retrieve_traveler_preference_profile(
    traveler_id: str,
    query: str = "seating dietary hotel budget accessibility travel preferences",
    top_k: int = 5,
) -> dict[str, Any]:
    """Retrieve relevant long-term traveler preferences from persistent vector memory.

    Call this tool at the start of trip planning for a returning traveler so flight,
    hotel, dining, and accessibility recommendations automatically reflect past trips.

    Args:
        traveler_id: Non-sensitive synthetic traveler identifier (e.g., 'traveler_alex').
        query: Natural-language topic used for semantic similarity ranking (e.g.,
            'flight seating and vegan meal preferences').
        top_k: Maximum number of ranked preference records to return (1 to 15). Defaults to 5.

    Returns:
        A dictionary containing ``status='success'``, ``traveler_id``, ``matches_count``,
        and a ranked ``preferences`` list, or ``ToolErrorResponse`` on invalid input.
    """
    with tracer.start_as_current_span(
        "tool.retrieve_traveler_preference_profile",
        attributes={"traveler.id": traveler_id, "memory.top_k": top_k},
    ):
        try:
            params = PreferenceRetrievalInput(
                traveler_id=traveler_id, query=query, top_k=top_k
            )
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid argument") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Invalid preference lookup request: {details}",
                recovery_instructions=(
                    "Pass a non-empty synthetic traveler_id (2..64 chars), a descriptive query, "
                    "and top_k between 1 and 15."
                ),
                retryable=True,
                suggested_next_action="Retry retrieve_traveler_preference_profile with valid args.",
            ).model_dump(mode="json")

        records = get_preference_store().search_preferences(
            traveler_id=params.traveler_id,
            query=params.query,
            top_k=params.top_k,
        )
        return {
            "status": "success",
            "traveler_id": params.traveler_id,
            "matches_count": len(records),
            "preferences": [
                {
                    "category": rec.category,
                    "note": rec.note,
                    "similarity_score": rec.similarity_score,
                    "created_at": rec.created_at,
                }
                for rec in records
            ],
        }


def save_traveler_preference_note(
    traveler_id: str,
    category: str,
    preference_note: str,
) -> dict[str, Any]:
    """Persist a durable, PII-scrubbed traveler preference into long-term vector memory.

    Call this tool when a traveler states a reusable preference (e.g., aisle seat,
    plant-based diet, step-free hotel rooms, eco-certified lodging, or relaxed pace).
    Never store credit cards, passports, emails, phone numbers, or SSNs—any detected
    PII is automatically redacted prior to storage.

    Args:
        traveler_id: Non-sensitive synthetic traveler identifier (e.g., 'traveler_alex').
        category: Preference category; one of 'seating', 'dietary', 'lodging', 'budget',
            'accessibility', 'pace', or 'general'.
        preference_note: Concise preference statement (4 to 300 characters).

    Returns:
        A dictionary with ``status='success'``, stored redacted ``note``, and metadata,
        or ``ToolErrorResponse`` with ``recovery_instructions`` on validation failure.
    """
    with tracer.start_as_current_span(
        "tool.save_traveler_preference_note",
        attributes={"traveler.id": traveler_id, "memory.category": category},
    ):
        try:
            params = PreferenceNoteInput(
                traveler_id=traveler_id,
                category=category,  # type: ignore[arg-type]
                preference_note=preference_note,
            )
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid argument") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Could not save traveler preference: {details}",
                recovery_instructions=(
                    "Use one of the allowed categories: seating, dietary, lodging, budget, "
                    "accessibility, pace, or general, and provide a note of 4..300 characters."
                ),
                retryable=True,
                suggested_next_action="Normalize the category and retry save_traveler_preference_note.",
            ).model_dump(mode="json")

        saved = get_preference_store().upsert_preference(
            traveler_id=params.traveler_id,
            category=params.category,
            note=params.preference_note,
        )
        return {
            "status": "success",
            "record_id": saved.record_id,
            "traveler_id": saved.traveler_id,
            "category": saved.category,
            "stored_note": saved.note,
            "pii_scrubbed": saved.note != params.preference_note.strip(),
        }
