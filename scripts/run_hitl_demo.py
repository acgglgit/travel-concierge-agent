#!/usr/bin/env python3
"""Interactive walkthrough demonstrating Human-in-the-Loop (HITL) booking confirmation.

Demonstrates the exact pause -> human review -> approve/reject -> resume
checkpoint enforced by ``confirm_and_book_flight_reservation``.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class _DemoConfirmation:
    confirmed: bool
    payload: dict[str, Any] | None = None


class _DemoToolContext:
    """Minimal stand-in mimicking ADK's ToolContext HITL pause/resume lifecycle."""

    def __init__(self, confirmation: _DemoConfirmation | None = None) -> None:
        self.tool_confirmation = confirmation
        self.requested_hint: str | None = None
        self.requested_payload: dict[str, Any] | None = None

    def request_confirmation(
        self, *, hint: str, payload: dict[str, Any] | None = None
    ) -> None:
        self.requested_hint = hint
        self.requested_payload = payload


def main() -> int:
    from travel_concierge.tools.booking_tools import confirm_and_book_flight_reservation

    print("=== Step 1: Agent invokes confirm_and_book_flight_reservation (no approval yet) ===")
    ctx_initial = _DemoToolContext()
    first_result = confirm_and_book_flight_reservation(
        flight_id="VC-101",
        departure_date="2026-10-10",
        traveler_alias="Alex Rivera",
        cabin_class="economy",
        passengers=1,
        seat_preference="aisle",
        tool_context=ctx_initial,  # type: ignore[arg-type]
    )
    print(json.dumps(first_result, indent=2))
    print(f"\nHITL Prompt Surfaced to Human:\n  {ctx_initial.requested_hint}\n")

    print("=== Step 2: Human approves -> ADK resumes tool with confirmed=True ===")
    ctx_approved = _DemoToolContext(
        confirmation=_DemoConfirmation(confirmed=True, payload={"approved_by": "human_reviewer"})
    )
    final_result = confirm_and_book_flight_reservation(
        flight_id="VC-101",
        departure_date="2026-10-10",
        traveler_alias="Alex Rivera",
        cabin_class="economy",
        passengers=1,
        seat_preference="aisle",
        tool_context=ctx_approved,  # type: ignore[arg-type]
    )
    print(json.dumps(final_result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
