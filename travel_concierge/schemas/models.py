"""Strict Pydantic v2 JSON schemas constraining all LLM tool calls and outputs.

Every tool validates incoming arguments against an explicit ``ConfigDict(extra="forbid")``
input schema and serializes responses through a strongly typed output schema so LLM
hallucinations, malformed parameters, or unexpected fields are caught deterministically.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SUPPORTED_IATA_CODES = ("SFO", "JFK", "LAX", "ORD", "NRT", "LHR", "CDG", "BCN", "FCO", "SIN")
CabinClass = Literal["economy", "premium_economy", "business"]
TravelPace = Literal["relaxed", "balanced", "packed"]


class ToolErrorResponse(BaseModel):
    """Structured error response giving the LLM explicit recovery instructions."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error category code.")
    message: str = Field(..., description="Human-readable description of what failed.")
    recovery_instructions: str = Field(
        ...,
        description="Actionable instructions explaining how the agent should recover.",
    )
    retryable: bool = Field(
        ..., description="Whether retrying with corrected arguments can succeed."
    )
    suggested_next_action: str = Field(
        ..., description="Specific follow-up step or clarifying question for the user."
    )
    invalid_fields: list[str] = Field(
        default_factory=list,
        description="List of input field names that failed validation, if applicable.",
    )


class FlightSearchInput(BaseModel):
    """Validated input schema for ``search_available_flights``."""

    model_config = ConfigDict(extra="forbid")

    origin_airport: str = Field(
        ...,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
        description="3-letter IATA origin airport code (e.g., 'SFO', 'JFK').",
    )
    destination_airport: str = Field(
        ...,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
        description="3-letter IATA destination airport code (e.g., 'NRT', 'LHR', 'BCN').",
    )
    departure_date: date = Field(
        ..., description="Outbound departure date in ISO-8601 format (YYYY-MM-DD)."
    )
    return_date: date | None = Field(
        default=None,
        description="Optional return date in ISO-8601 format (YYYY-MM-DD) for round-trip flights.",
    )
    cabin_class: CabinClass = Field(
        default="economy",
        description="Cabin tier: 'economy', 'premium_economy', or 'business'.",
    )
    passengers: int = Field(
        default=1, ge=1, le=9, description="Number of travelers (1 to 9)."
    )
    max_price_usd: float | None = Field(
        default=None,
        gt=0,
        le=50000,
        description="Optional per-ticket price ceiling in USD.",
    )
    nonstop_only: bool = Field(
        default=False, description="When true, return only direct nonstop flights."
    )

    @field_validator("origin_airport", "destination_airport")
    @classmethod
    def _uppercase_iata(cls, value: str) -> str:
        return value.strip().upper()

    @model_validator(mode="after")
    def _validate_route_and_dates(self) -> FlightSearchInput:
        if self.origin_airport == self.destination_airport:
            raise ValueError("origin_airport and destination_airport must be different.")
        if self.return_date is not None and self.return_date <= self.departure_date:
            raise ValueError("return_date must be strictly after departure_date.")
        return self


class FlightOption(BaseModel):
    """Single synthetic flight itinerary option."""

    model_config = ConfigDict(extra="forbid")

    flight_id: str = Field(..., description="Unique synthetic flight identifier.")
    airline: str = Field(..., description="Synthetic carrier name.")
    origin_airport: str = Field(..., description="3-letter IATA origin code.")
    destination_airport: str = Field(..., description="3-letter IATA destination code.")
    departure_date: str = Field(..., description="Departure date (YYYY-MM-DD).")
    departure_time_local: str = Field(..., description="Local departure time (HH:MM).")
    arrival_time_local: str = Field(..., description="Local arrival time (HH:MM).")
    duration_hours: float = Field(..., gt=0, description="Total travel duration in hours.")
    stops: int = Field(..., ge=0, description="Number of intermediate stops (0 = nonstop).")
    cabin_class: CabinClass = Field(..., description="Selected cabin class.")
    price_per_passenger_usd: float = Field(..., gt=0, description="Fare per passenger in USD.")
    total_price_usd: float = Field(..., gt=0, description="Total fare for all passengers in USD.")
    refundable: bool = Field(..., description="Whether free cancellation is included.")
    seats_remaining: int = Field(..., ge=0, description="Synthetic seat availability.")


class FlightSearchOutput(BaseModel):
    """Validated output schema for ``search_available_flights``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    origin_airport: str
    destination_airport: str
    departure_date: str
    return_date: str | None = None
    passengers: int
    total_matches: int
    flights: list[FlightOption]


class HotelSearchInput(BaseModel):
    """Validated input schema for ``search_boutique_hotels``."""

    model_config = ConfigDict(extra="forbid")

    city_code: str = Field(
        ...,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
        description="3-letter destination city/airport code (e.g., 'NRT', 'CDG', 'BCN').",
    )
    check_in_date: date = Field(..., description="Hotel check-in date (YYYY-MM-DD).")
    check_out_date: date = Field(..., description="Hotel check-out date (YYYY-MM-DD).")
    guests: int = Field(default=1, ge=1, le=8, description="Number of guests (1 to 8).")
    max_nightly_rate_usd: float | None = Field(
        default=None, gt=0, le=10000, description="Maximum nightly room rate in USD."
    )
    min_star_rating: float = Field(
        default=3.0, ge=1.0, le=5.0, description="Minimum star rating (1.0 to 5.0)."
    )
    required_amenities: list[str] = Field(
        default_factory=list,
        description="Required amenities (e.g., 'wifi', 'breakfast', 'gym', 'accessible').",
    )

    @field_validator("city_code")
    @classmethod
    def _uppercase_city(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("required_amenities")
    @classmethod
    def _normalize_amenities(cls, values: list[str]) -> list[str]:
        return [item.strip().lower() for item in values if item.strip()]

    @model_validator(mode="after")
    def _validate_stay_dates(self) -> HotelSearchInput:
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be strictly after check_in_date.")
        if (self.check_out_date - self.check_in_date).days > 30:
            raise ValueError("Single hotel stay cannot exceed 30 nights.")
        return self


class HotelOption(BaseModel):
    """Single synthetic boutique hotel option."""

    model_config = ConfigDict(extra="forbid")

    hotel_id: str
    name: str
    city_code: str
    city_name: str
    neighborhood: str
    star_rating: float = Field(..., ge=1.0, le=5.0)
    nightly_rate_usd: float = Field(..., gt=0)
    total_stay_usd: float = Field(..., gt=0)
    nights: int = Field(..., ge=1)
    amenities: list[str]
    free_cancellation: bool
    sustainability_certified: bool


class HotelSearchOutput(BaseModel):
    """Validated output schema for ``search_boutique_hotels``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    city_code: str
    check_in_date: str
    check_out_date: str
    nights: int
    total_matches: int
    hotels: list[HotelOption]


class WeatherAdvisoryInput(BaseModel):
    """Validated input schema for ``fetch_destination_weather_advisory``."""

    model_config = ConfigDict(extra="forbid")

    city_code: str = Field(
        ...,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
        description="3-letter destination city/airport code (e.g., 'NRT', 'LHR', 'BCN').",
    )
    travel_month: int = Field(
        ..., ge=1, le=12, description="Calendar month number (1 = Jan .. 12 = Dec)."
    )

    @field_validator("city_code")
    @classmethod
    def _uppercase_city(cls, value: str) -> str:
        return value.strip().upper()


class WeatherAdvisoryOutput(BaseModel):
    """Validated output schema for ``fetch_destination_weather_advisory``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    city_code: str
    city_name: str
    travel_month: int
    season_label: str
    avg_high_c: int
    avg_low_c: int
    precipitation_chance_pct: int = Field(..., ge=0, le=100)
    advisory_summary: str
    packing_recommendations: list[str]


class BudgetBreakdownInput(BaseModel):
    """Validated input schema for ``calculate_trip_budget_breakdown``."""

    model_config = ConfigDict(extra="forbid")

    flight_total_usd: float = Field(..., ge=0, description="Total flight cost in USD.")
    hotel_total_usd: float = Field(..., ge=0, description="Total hotel cost in USD.")
    trip_days: int = Field(..., ge=1, le=30, description="Total number of trip days.")
    travelers: int = Field(default=1, ge=1, le=9, description="Number of travelers.")
    daily_food_and_activity_usd_per_person: float = Field(
        default=125.0,
        ge=20.0,
        le=2000.0,
        description="Estimated daily dining/activity spend per traveler in USD.",
    )
    target_budget_usd: float | None = Field(
        default=None,
        gt=0,
        description="Optional ceiling budget in USD to check compliance against.",
    )
    contingency_pct: float = Field(
        default=0.10,
        ge=0.0,
        le=0.30,
        description="Contingency buffer fraction (default 0.10 = 10%).",
    )


class BudgetBreakdownOutput(BaseModel):
    """Validated output schema for ``calculate_trip_budget_breakdown``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    flight_total_usd: float
    hotel_total_usd: float
    food_and_activities_usd: float
    contingency_usd: float
    estimated_grand_total_usd: float
    per_traveler_usd: float
    target_budget_usd: float | None = None
    within_budget: bool
    variance_usd: float | None = None
    optimization_tip: str


class FlightBookingInput(BaseModel):
    """Validated input schema for HITL tool ``confirm_and_book_flight_reservation``."""

    model_config = ConfigDict(extra="forbid")

    flight_id: str = Field(
        ...,
        min_length=4,
        max_length=24,
        description="Synthetic flight ID returned by search_available_flights (e.g., 'VC-101').",
    )
    departure_date: date = Field(..., description="Departure date (YYYY-MM-DD).")
    cabin_class: CabinClass = Field(default="economy")
    passengers: int = Field(default=1, ge=1, le=9)
    traveler_alias: str = Field(
        ...,
        min_length=2,
        max_length=60,
        description="Non-sensitive synthetic traveler display name (do NOT pass passport/SSN).",
    )
    seat_preference: Literal["aisle", "window", "any"] = Field(default="any")


class HotelBookingInput(BaseModel):
    """Validated input schema for HITL tool ``confirm_and_book_hotel_reservation``."""

    model_config = ConfigDict(extra="forbid")

    hotel_id: str = Field(
        ...,
        min_length=5,
        max_length=24,
        description="Synthetic hotel ID returned by search_boutique_hotels (e.g., 'HTL-NRT-01').",
    )
    check_in_date: date = Field(..., description="Hotel check-in date (YYYY-MM-DD).")
    check_out_date: date = Field(..., description="Hotel check-out date (YYYY-MM-DD).")
    guests: int = Field(default=1, ge=1, le=8)
    guest_alias: str = Field(
        ...,
        min_length=2,
        max_length=60,
        description="Synthetic guest display name for the reservation.",
    )
    special_requests: str = Field(
        default="",
        max_length=200,
        description="Optional non-sensitive stay preferences (e.g., 'quiet floor, vegan breakfast').",
    )

    @model_validator(mode="after")
    def _validate_dates(self) -> HotelBookingInput:
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be strictly after check_in_date.")
        return self


class CancelReservationInput(BaseModel):
    """Validated input schema for HITL tool ``cancel_confirmed_travel_reservation``."""

    model_config = ConfigDict(extra="forbid")

    reservation_code: str = Field(
        ...,
        pattern=r"^VC-[A-Z0-9]{6,12}$",
        description="VoyageCraft synthetic reservation code (e.g., 'VC-FLT1234').",
    )
    cancellation_reason: str = Field(
        ...,
        min_length=3,
        max_length=200,
        description="Short reason for canceling the reservation.",
    )


class BookingConfirmationOutput(BaseModel):
    """Structured outcome returned by HITL booking tools."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["confirmed", "pending_human_confirmation", "cancelled_by_human"]
    reservation_code: str | None = None
    item_type: Literal["flight", "hotel"]
    item_id: str
    summary: str
    total_charged_usd: float = Field(..., ge=0)
    cancellation_policy: str
    human_approval_required: bool
    next_steps: str


class CancelReservationOutput(BaseModel):
    """Structured outcome returned by ``cancel_confirmed_travel_reservation``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["cancelled", "pending_human_confirmation", "kept_by_human"]
    reservation_code: str
    refund_amount_usd: float = Field(..., ge=0)
    message: str


class PreferenceRetrievalInput(BaseModel):
    """Validated input schema for ``retrieve_traveler_preference_profile``."""

    model_config = ConfigDict(extra="forbid")

    traveler_id: str = Field(..., min_length=2, max_length=64)
    query: str = Field(
        default="seating dietary hotel budget travel preferences",
        min_length=2,
        max_length=250,
    )
    top_k: int = Field(default=5, ge=1, le=15)


class PreferenceNoteInput(BaseModel):
    """Validated input schema for ``save_traveler_preference_note``."""

    model_config = ConfigDict(extra="forbid")

    traveler_id: str = Field(..., min_length=2, max_length=64)
    category: Literal["seating", "dietary", "lodging", "budget", "accessibility", "pace", "general"]
    preference_note: str = Field(
        ...,
        min_length=4,
        max_length=300,
        description="Travel preference note (automatically PII-redacted before persistence).",
    )


class ItineraryEvaluationReport(BaseModel):
    """Strict output schema for the self-evaluation Critic agent."""

    model_config = ConfigDict(extra="forbid")

    approved: bool = Field(
        ..., description="True only when all grounding, budget, and safety checks pass."
    )
    overall_score: int = Field(..., ge=0, le=100, description="Holistic quality score (0-100).")
    budget_compliant: bool = Field(
        ..., description="True if total cost stays within the traveler's stated budget."
    )
    grounded_in_tool_data: bool = Field(
        ...,
        description="True if all flight IDs, hotel IDs, and prices match tool outputs verbatim.",
    )
    preferences_respected: bool = Field(
        ..., description="True if dietary, seating, pace, and accessibility preferences are honored."
    )
    pii_safe: bool = Field(
        ..., description="True if no raw PII appears in the draft itinerary."
    )
    issues_found: list[str] = Field(
        default_factory=list,
        description="Specific defects that must be fixed before presenting the itinerary.",
    )
    revision_guidance: str = Field(
        default="",
        description="Actionable instructions for the Itinerary Architect if approved=False.",
    )


def export_all_json_schemas() -> dict[str, dict[str, Any]]:
    """Return standard JSON Schema Draft 2020-12 definitions for all tool contracts."""
    models: list[type[BaseModel]] = [
        FlightSearchInput,
        FlightSearchOutput,
        HotelSearchInput,
        HotelSearchOutput,
        WeatherAdvisoryInput,
        WeatherAdvisoryOutput,
        BudgetBreakdownInput,
        BudgetBreakdownOutput,
        FlightBookingInput,
        HotelBookingInput,
        CancelReservationInput,
        BookingConfirmationOutput,
        CancelReservationOutput,
        PreferenceRetrievalInput,
        PreferenceNoteInput,
        ItineraryEvaluationReport,
        ToolErrorResponse,
    ]
    return {model.__name__: model.model_json_schema() for model in models}
