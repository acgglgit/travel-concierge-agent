"""High-stakes booking and cancellation tools gated by Human-in-the-Loop (HITL) hooks.

Every state-mutating reservation tool enforces explicit human confirmation through
ADK's ``tool_context.request_confirmation(...)`` checkpoint (backed by
``ResumabilityConfig(is_resumable=True)``). Execution pauses on the first call and
cannot charge or modify reservations until a human explicitly approves.
"""

from __future__ import annotations

from typing import Any

from google.adk.tools.tool_context import ToolContext
from pydantic import ValidationError

from travel_concierge.config.settings import get_settings
from travel_concierge.data.synthetic_catalog import (
    CABIN_PRICE_MULTIPLIERS,
    SYNTHETIC_FLIGHTS,
    SYNTHETIC_HOTELS,
    get_reservation_ledger,
)
from travel_concierge.observability.pii_redactor import get_pii_redactor
from travel_concierge.observability.tracing import get_tracer
from travel_concierge.schemas.models import (
    BookingConfirmationOutput,
    CancelReservationInput,
    CancelReservationOutput,
    FlightBookingInput,
    HotelBookingInput,
    ToolErrorResponse,
)

tracer = get_tracer("travel_concierge.tools.booking")


def confirm_and_book_flight_reservation(
    flight_id: str,
    departure_date: str,
    traveler_alias: str,
    tool_context: ToolContext,
    cabin_class: str = "economy",
    passengers: int = 1,
    seat_preference: str = "any",
) -> dict[str, Any]:
    """Book a synthetic flight reservation ONLY after explicit human confirmation (HITL).

    This is a high-stakes financial action. On first invocation, the tool validates
    the synthetic flight and spend policy, then pauses execution via
    ``tool_context.request_confirmation(...)`` so a human traveler can inspect the
    total USD charge and cancellation policy before approving or declining.

    Args:
        flight_id: Exact synthetic flight ID from ``search_available_flights`` (e.g., 'VC-101').
        departure_date: Departure date in strict ISO-8601 format 'YYYY-MM-DD'.
        traveler_alias: Non-sensitive synthetic traveler name (e.g., 'Alex Rivera').
            Never pass credit cards, passport numbers, or SSNs.
        tool_context: ADK runtime ``ToolContext`` providing HITL ``request_confirmation``
            and ``tool_confirmation`` state (injected automatically by ADK).
        cabin_class: Selected cabin class: 'economy', 'premium_economy', or 'business'.
        passengers: Number of passengers (1 to 9). Defaults to 1.
        seat_preference: Seat choice: 'aisle', 'window', or 'any'. Defaults to 'any'.

    Returns:
        A dictionary matching ``BookingConfirmationOutput`` with ``status`` set to
        ``'pending_human_confirmation'``, ``'confirmed'``, or ``'cancelled_by_human'``,
        or ``ToolErrorResponse`` with actionable ``recovery_instructions``.
    """
    with tracer.start_as_current_span(
        "tool.confirm_and_book_flight_reservation",
        attributes={"travel.flight_id": flight_id, "travel.passengers": passengers},
    ):
        try:
            params = FlightBookingInput(
                flight_id=flight_id,
                departure_date=departure_date,  # type: ignore[arg-type]
                cabin_class=cabin_class,  # type: ignore[arg-type]
                passengers=passengers,
                traveler_alias=traveler_alias,
                seat_preference=seat_preference,  # type: ignore[arg-type]
            )
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid argument") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Flight booking arguments are invalid: {details}",
                recovery_instructions=(
                    "Verify flight_id from search_available_flights, departure_date as "
                    "'YYYY-MM-DD', cabin_class, passengers (1..9), and non-sensitive traveler_alias."
                ),
                retryable=True,
                suggested_next_action="Ask the traveler to confirm missing booking details.",
            ).model_dump(mode="json")

        flight = next(
            (f for f in SYNTHETIC_FLIGHTS if f["flight_id"].upper() == params.flight_id.upper()),
            None,
        )
        if flight is None:
            return ToolErrorResponse(
                error_code="FLIGHT_NOT_FOUND",
                message=f"Flight ID '{params.flight_id}' does not exist in the synthetic catalog.",
                recovery_instructions=(
                    "Never guess flight IDs. Call search_available_flights first and pass one "
                    "of the returned flight_id values."
                ),
                retryable=True,
                suggested_next_action="Run search_available_flights for the requested route.",
                invalid_fields=["flight_id"],
            ).model_dump(mode="json")

        multiplier = CABIN_PRICE_MULTIPLIERS[params.cabin_class]
        total_usd = round(flight["base_economy_usd"] * multiplier * params.passengers, 2)
        max_cap = get_settings().max_single_booking_usd
        if total_usd > max_cap:
            return ToolErrorResponse(
                error_code="SPEND_LIMIT_EXCEEDED",
                message=(
                    f"Flight total (${total_usd:,.2f}) exceeds the single-booking policy limit "
                    f"of ${max_cap:,.2f}."
                ),
                recovery_instructions=(
                    "Inform the traveler of the policy ceiling and offer economy fare options "
                    "or split bookings."
                ),
                retryable=False,
                suggested_next_action="Search for lower-cost economy flights within policy limits.",
            ).model_dump(mode="json")

        safe_alias = get_pii_redactor().redact_text(params.traveler_alias)
        cancellation_policy = (
            "Free cancellation up to 24 hours before departure."
            if flight["refundable"]
            else "Non-refundable promotional synthetic fare."
        )
        summary = (
            f"{flight['airline']} {flight['flight_id']} "
            f"({flight['origin_airport']}->{flight['destination_airport']}) on "
            f"{params.departure_date.isoformat()} | {params.cabin_class} x{params.passengers} | "
            f"Seat: {params.seat_preference} | Traveler: {safe_alias}"
        )

        # --- Mandatory Human-in-the-Loop (HITL) Confirmation Checkpoint ---
        confirmation = getattr(tool_context, "tool_confirmation", None)
        if confirmation is None:
            tool_context.request_confirmation(
                hint=(
                    f"Confirm synthetic flight booking for ${total_usd:,.2f}? "
                    f"{summary}. Policy: {cancellation_policy}"
                ),
                payload={
                    "action": "book_flight",
                    "flight_id": flight["flight_id"],
                    "total_usd": total_usd,
                    "cancellation_policy": cancellation_policy,
                    "traveler_alias": safe_alias,
                },
            )
            return BookingConfirmationOutput(
                status="pending_human_confirmation",
                reservation_code=None,
                item_type="flight",
                item_id=flight["flight_id"],
                summary=summary,
                total_charged_usd=total_usd,
                cancellation_policy=cancellation_policy,
                human_approval_required=True,
                next_steps=(
                    "Paused for human confirmation. Present the itemized price and "
                    "cancellation policy and await explicit approval."
                ),
            ).model_dump(mode="json")

        if not confirmation.confirmed:
            return BookingConfirmationOutput(
                status="cancelled_by_human",
                reservation_code=None,
                item_type="flight",
                item_id=flight["flight_id"],
                summary=summary,
                total_charged_usd=0.0,
                cancellation_policy=cancellation_policy,
                human_approval_required=True,
                next_steps="Booking declined by human traveler; no charge was created.",
            ).model_dump(mode="json")

        record = get_reservation_ledger().create_reservation(
            item_type="flight",
            item_id=flight["flight_id"],
            traveler_alias=safe_alias,
            total_usd=total_usd,
            refundable=bool(flight["refundable"]),
            summary=summary,
        )
        return BookingConfirmationOutput(
            status="confirmed",
            reservation_code=record.reservation_code,
            item_type="flight",
            item_id=flight["flight_id"],
            summary=summary,
            total_charged_usd=record.total_usd,
            cancellation_policy=cancellation_policy,
            human_approval_required=True,
            next_steps=(
                f"Synthetic flight confirmed under code {record.reservation_code}. "
                "Share this code so the traveler can reference or cancel later."
            ),
        ).model_dump(mode="json")


def confirm_and_book_hotel_reservation(
    hotel_id: str,
    check_in_date: str,
    check_out_date: str,
    guest_alias: str,
    tool_context: ToolContext,
    guests: int = 1,
    special_requests: str = "",
) -> dict[str, Any]:
    """Book a synthetic boutique hotel stay ONLY after explicit human confirmation (HITL).

    Validates the hotel ID, stay dates, and spend policy, then pauses execution via
    ``tool_context.request_confirmation(...)`` so the human traveler explicitly
    approves the total USD stay cost before committing the reservation.

    Args:
        hotel_id: Exact synthetic hotel ID from ``search_boutique_hotels`` (e.g., 'HTL-NRT-01').
        check_in_date: Check-in date in strict ISO-8601 format 'YYYY-MM-DD'.
        check_out_date: Check-out date in 'YYYY-MM-DD' format (must follow check-in).
        guest_alias: Non-sensitive synthetic guest name (e.g., 'Alex Rivera').
        tool_context: ADK runtime ``ToolContext`` providing HITL confirmation state.
        guests: Number of guests (1 to 8). Defaults to 1.
        special_requests: Optional non-sensitive stay preferences (e.g., 'quiet floor').

    Returns:
        A dictionary matching ``BookingConfirmationOutput`` or ``ToolErrorResponse``.
    """
    with tracer.start_as_current_span(
        "tool.confirm_and_book_hotel_reservation",
        attributes={"travel.hotel_id": hotel_id, "travel.guests": guests},
    ):
        try:
            params = HotelBookingInput(
                hotel_id=hotel_id,
                check_in_date=check_in_date,  # type: ignore[arg-type]
                check_out_date=check_out_date,  # type: ignore[arg-type]
                guests=guests,
                guest_alias=guest_alias,
                special_requests=special_requests,
            )
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid argument") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Hotel booking arguments are invalid: {details}",
                recovery_instructions=(
                    "Verify hotel_id from search_boutique_hotels, check_out_date after "
                    "check_in_date, guests in 1..8, and a non-sensitive guest_alias."
                ),
                retryable=True,
                suggested_next_action="Clarify dates or hotel selection with the traveler.",
            ).model_dump(mode="json")

        hotel = next(
            (h for h in SYNTHETIC_HOTELS if h["hotel_id"].upper() == params.hotel_id.upper()),
            None,
        )
        if hotel is None:
            return ToolErrorResponse(
                error_code="HOTEL_NOT_FOUND",
                message=f"Hotel ID '{params.hotel_id}' does not exist in the synthetic catalog.",
                recovery_instructions=(
                    "Call search_boutique_hotels first and pass an exact hotel_id from the results."
                ),
                retryable=True,
                suggested_next_action="Run search_boutique_hotels for the target city.",
                invalid_fields=["hotel_id"],
            ).model_dump(mode="json")

        nights = (params.check_out_date - params.check_in_date).days
        guest_surcharge = 1.0 + max(0, params.guests - 2) * 0.15
        total_usd = round(hotel["nightly_rate_usd"] * guest_surcharge * nights, 2)
        max_cap = get_settings().max_single_booking_usd
        if total_usd > max_cap:
            return ToolErrorResponse(
                error_code="SPEND_LIMIT_EXCEEDED",
                message=(
                    f"Hotel stay total (${total_usd:,.2f}) exceeds single-booking policy limit "
                    f"of ${max_cap:,.2f}."
                ),
                recovery_instructions=(
                    "Propose a lower nightly rate option or shorter stay within policy limits."
                ),
                retryable=False,
                suggested_next_action="Search for more economical boutique hotels in the same city.",
            ).model_dump(mode="json")

        redactor = get_pii_redactor()
        safe_alias = redactor.redact_text(params.guest_alias)
        safe_requests = redactor.redact_text(params.special_requests)
        cancellation_policy = (
            "Free cancellation up to 48 hours before check-in."
            if hotel["free_cancellation"]
            else "Non-refundable synthetic hotel rate."
        )
        summary = (
            f"{hotel['name']} ({hotel['hotel_id']}, {hotel['neighborhood']}) | "
            f"{params.check_in_date.isoformat()} to {params.check_out_date.isoformat()} "
            f"({nights} nights, {params.guests} guests) | Guest: {safe_alias}"
        )
        if safe_requests:
            summary = f"{summary} | Notes: {safe_requests}"

        confirmation = getattr(tool_context, "tool_confirmation", None)
        if confirmation is None:
            tool_context.request_confirmation(
                hint=(
                    f"Confirm synthetic hotel stay for ${total_usd:,.2f}? "
                    f"{summary}. Policy: {cancellation_policy}"
                ),
                payload={
                    "action": "book_hotel",
                    "hotel_id": hotel["hotel_id"],
                    "total_usd": total_usd,
                    "nights": nights,
                    "cancellation_policy": cancellation_policy,
                    "guest_alias": safe_alias,
                },
            )
            return BookingConfirmationOutput(
                status="pending_human_confirmation",
                reservation_code=None,
                item_type="hotel",
                item_id=hotel["hotel_id"],
                summary=summary,
                total_charged_usd=total_usd,
                cancellation_policy=cancellation_policy,
                human_approval_required=True,
                next_steps="Paused for human confirmation before booking the hotel stay.",
            ).model_dump(mode="json")

        if not confirmation.confirmed:
            return BookingConfirmationOutput(
                status="cancelled_by_human",
                reservation_code=None,
                item_type="hotel",
                item_id=hotel["hotel_id"],
                summary=summary,
                total_charged_usd=0.0,
                cancellation_policy=cancellation_policy,
                human_approval_required=True,
                next_steps="Hotel booking declined by human traveler; no reservation made.",
            ).model_dump(mode="json")

        record = get_reservation_ledger().create_reservation(
            item_type="hotel",
            item_id=hotel["hotel_id"],
            traveler_alias=safe_alias,
            total_usd=total_usd,
            refundable=bool(hotel["free_cancellation"]),
            summary=summary,
        )
        return BookingConfirmationOutput(
            status="confirmed",
            reservation_code=record.reservation_code,
            item_type="hotel",
            item_id=hotel["hotel_id"],
            summary=summary,
            total_charged_usd=record.total_usd,
            cancellation_policy=cancellation_policy,
            human_approval_required=True,
            next_steps=f"Synthetic hotel confirmed under code {record.reservation_code}.",
        ).model_dump(mode="json")


def cancel_confirmed_travel_reservation(
    reservation_code: str,
    cancellation_reason: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Cancel an existing synthetic reservation ONLY after explicit human confirmation (HITL).

    Because cancelling a booking can incur fees or forfeit non-refundable fares,
    this tool always pauses via ``tool_context.request_confirmation(...)`` to show
    the calculated refund amount before completing the cancellation.

    Args:
        reservation_code: Synthetic VoyageCraft booking code (pattern 'VC-[A-Z0-9]{6,12}').
        cancellation_reason: Short explanation of why the traveler is cancelling.
        tool_context: ADK runtime ``ToolContext`` providing HITL confirmation state.

    Returns:
        A dictionary matching ``CancelReservationOutput`` or ``ToolErrorResponse``.
    """
    with tracer.start_as_current_span(
        "tool.cancel_confirmed_travel_reservation",
        attributes={"travel.reservation_code": reservation_code},
    ):
        try:
            params = CancelReservationInput(
                reservation_code=reservation_code.strip().upper(),
                cancellation_reason=cancellation_reason,
            )
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid argument") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Invalid cancellation request: {details}",
                recovery_instructions=(
                    "Reservation codes follow pattern 'VC-FLTXXXXXX' or 'VC-HTLXXXXXX'. "
                    "Ask the traveler to double-check their reservation code."
                ),
                retryable=True,
                suggested_next_action="Ask the traveler for their exact VoyageCraft booking code.",
                invalid_fields=["reservation_code"],
            ).model_dump(mode="json")

        ledger = get_reservation_ledger()
        record = ledger.get(params.reservation_code)
        if record is None:
            return ToolErrorResponse(
                error_code="RESERVATION_NOT_FOUND",
                message=f"Reservation code '{params.reservation_code}' was not found.",
                recovery_instructions=(
                    "Inform the traveler that no active synthetic booking matches that code "
                    "and ask them to verify the exact confirmation code."
                ),
                retryable=True,
                suggested_next_action="Ask the traveler to confirm their reservation code.",
                invalid_fields=["reservation_code"],
            ).model_dump(mode="json")

        if record.status == "cancelled":
            return ToolErrorResponse(
                error_code="RESERVATION_ALREADY_CANCELLED",
                message=f"Reservation '{params.reservation_code}' is already cancelled.",
                recovery_instructions="Confirm to the traveler that no further action is needed.",
                retryable=False,
                suggested_next_action="Offer to search for replacement flights or hotels.",
            ).model_dump(mode="json")

        refund_amount = record.total_usd if record.refundable else 0.0
        confirmation = getattr(tool_context, "tool_confirmation", None)
        if confirmation is None:
            tool_context.request_confirmation(
                hint=(
                    f"Confirm cancellation of {params.reservation_code} "
                    f"({record.summary})? Refundable amount: ${refund_amount:,.2f}."
                ),
                payload={
                    "action": "cancel_reservation",
                    "reservation_code": params.reservation_code,
                    "refund_amount_usd": refund_amount,
                    "reason": get_pii_redactor().redact_text(params.cancellation_reason),
                },
            )
            return CancelReservationOutput(
                status="pending_human_confirmation",
                reservation_code=params.reservation_code,
                refund_amount_usd=refund_amount,
                message=(
                    f"Paused for human confirmation before cancelling {params.reservation_code} "
                    f"(estimated refund: ${refund_amount:,.2f})."
                ),
            ).model_dump(mode="json")

        if not confirmation.confirmed:
            return CancelReservationOutput(
                status="kept_by_human",
                reservation_code=params.reservation_code,
                refund_amount_usd=0.0,
                message=f"Cancellation aborted by human; {params.reservation_code} remains active.",
            ).model_dump(mode="json")

        ledger.cancel(params.reservation_code)
        return CancelReservationOutput(
            status="cancelled",
            reservation_code=params.reservation_code,
            refund_amount_usd=refund_amount,
            message=(
                f"Reservation {params.reservation_code} cancelled. "
                f"Synthetic refund issued: ${refund_amount:,.2f}."
            ),
        ).model_dump(mode="json")
