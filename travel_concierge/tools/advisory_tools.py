"""Destination weather advisory and auditable trip budget calculation tools."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from travel_concierge.data.synthetic_catalog import (
    DESTINATION_CITIES,
    SYNTHETIC_WEATHER,
    month_to_season,
)
from travel_concierge.observability.tracing import get_tracer
from travel_concierge.schemas.models import (
    BudgetBreakdownInput,
    BudgetBreakdownOutput,
    ToolErrorResponse,
    WeatherAdvisoryInput,
    WeatherAdvisoryOutput,
)

tracer = get_tracer("travel_concierge.tools.advisory")


def fetch_destination_weather_advisory(
    city_code: str,
    travel_month: int,
) -> dict[str, Any]:
    """Retrieve seasonal climate norms and packing advice for a destination city.

    Use this tool before drafting a day-by-day itinerary so outdoor vs. indoor
    activities and packing checklists match the destination's season.

    Args:
        city_code: 3-letter destination city/airport code (e.g., 'NRT', 'LHR',
            'CDG', 'BCN', 'FCO', 'SIN').
        travel_month: Integer month of travel from 1 (January) to 12 (December).

    Returns:
        A dictionary matching ``WeatherAdvisoryOutput`` containing seasonal temperatures,
        precipitation chance, summary, and packing recommendations, or ``ToolErrorResponse``
        with explicit ``recovery_instructions``.
    """
    with tracer.start_as_current_span(
        "tool.fetch_destination_weather_advisory",
        attributes={"travel.city_code": city_code, "travel.month": travel_month},
    ):
        try:
            params = WeatherAdvisoryInput(city_code=city_code, travel_month=travel_month)
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid value") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Invalid weather advisory query: {details}",
                recovery_instructions=(
                    "Provide a 3-letter city_code (e.g., 'NRT', 'BCN') and an integer "
                    "travel_month between 1 and 12."
                ),
                retryable=True,
                suggested_next_action=(
                    "Extract the numeric month from the traveler's departure date and retry."
                ),
            ).model_dump(mode="json")

        city_weather = SYNTHETIC_WEATHER.get(params.city_code)
        if city_weather is None:
            supported = sorted(SYNTHETIC_WEATHER)
            return ToolErrorResponse(
                error_code="UNSUPPORTED_WEATHER_CITY",
                message=f"No synthetic weather profile exists for '{params.city_code}'.",
                recovery_instructions=(
                    f"Supported weather destination codes are: {', '.join(supported)}. "
                    "Retry with a supported destination code or note general seasonal guidance."
                ),
                retryable=True,
                suggested_next_action=(
                    f"Confirm whether the destination maps to one of: {', '.join(supported)}."
                ),
                invalid_fields=["city_code"],
            ).model_dump(mode="json")

        season = month_to_season(params.travel_month)
        profile = city_weather[season]
        return WeatherAdvisoryOutput(
            city_code=params.city_code,
            city_name=DESTINATION_CITIES[params.city_code],
            travel_month=params.travel_month,
            season_label=season,
            avg_high_c=profile["avg_high_c"],
            avg_low_c=profile["avg_low_c"],
            precipitation_chance_pct=profile["precip"],
            advisory_summary=profile["summary"],
            packing_recommendations=list(profile["packing"]),
        ).model_dump(mode="json")


def calculate_trip_budget_breakdown(
    flight_total_usd: float,
    hotel_total_usd: float,
    trip_days: int,
    travelers: int = 1,
    daily_food_and_activity_usd_per_person: float = 125.0,
    target_budget_usd: float | None = None,
    contingency_pct: float = 0.10,
) -> dict[str, Any]:
    """Compute an exact, auditable USD trip budget breakdown and budget compliance check.

    Always invoke this tool instead of performing mental arithmetic in prompts so the
    itinerary totals, contingency buffer, and budget variance are deterministic.

    Args:
        flight_total_usd: Combined airfare total in USD for all travelers (>= 0).
        hotel_total_usd: Combined hotel stay total in USD (>= 0).
        trip_days: Total duration of the trip in days (integer 1 to 30).
        travelers: Number of travelers sharing the itinerary (integer 1 to 9).
        daily_food_and_activity_usd_per_person: Estimated daily dining, local transit,
            and sightseeing budget per person in USD (20.0 to 2000.0). Defaults to 125.0.
        target_budget_usd: Optional overall USD ceiling requested by the traveler.
        contingency_pct: Contingency reserve fraction between 0.0 and 0.30 (default 0.10).

    Returns:
        A dictionary matching ``BudgetBreakdownOutput`` with itemized costs, grand total,
        ``within_budget`` boolean, ``variance_usd``, and an actionable ``optimization_tip``,
        or ``ToolErrorResponse`` on invalid numeric parameters.
    """
    with tracer.start_as_current_span(
        "tool.calculate_trip_budget_breakdown",
        attributes={"travel.trip_days": trip_days, "travel.travelers": travelers},
    ):
        try:
            params = BudgetBreakdownInput(
                flight_total_usd=flight_total_usd,
                hotel_total_usd=hotel_total_usd,
                trip_days=trip_days,
                travelers=travelers,
                daily_food_and_activity_usd_per_person=daily_food_and_activity_usd_per_person,
                target_budget_usd=target_budget_usd,
                contingency_pct=contingency_pct,
            )
        except ValidationError as exc:
            details = "; ".join(err.get("msg", "Invalid value") for err in exc.errors())
            return ToolErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message=f"Invalid budget calculation inputs: {details}",
                recovery_instructions=(
                    "Ensure costs are non-negative numbers, trip_days is 1..30, travelers "
                    "is 1..9, and contingency_pct is between 0.0 and 0.30."
                ),
                retryable=True,
                suggested_next_action="Recheck tool outputs for flight and hotel totals and retry.",
            ).model_dump(mode="json")

        food_and_activities = round(
            params.trip_days
            * params.travelers
            * params.daily_food_and_activity_usd_per_person,
            2,
        )
        subtotal = params.flight_total_usd + params.hotel_total_usd + food_and_activities
        contingency = round(subtotal * params.contingency_pct, 2)
        grand_total = round(subtotal + contingency, 2)
        per_traveler = round(grand_total / params.travelers, 2)

        within_budget = True
        variance: float | None = None
        optimization_tip = (
            "Budget allocation looks balanced with a healthy contingency reserve."
        )
        if params.target_budget_usd is not None:
            variance = round(params.target_budget_usd - grand_total, 2)
            within_budget = variance >= 0
            if not within_budget:
                over_by = abs(variance)
                optimization_tip = (
                    f"Plan exceeds target budget by ${over_by:,.2f}. Consider a 1-stop flight, "
                    "a lower-cost boutique neighborhood, or trimming 1 hotel night."
                )
            elif variance > params.target_budget_usd * 0.2:
                optimization_tip = (
                    f"Plan leaves ${variance:,.2f} under budget—room for premium dining or "
                    "refundable fare upgrades."
                )

        return BudgetBreakdownOutput(
            flight_total_usd=round(params.flight_total_usd, 2),
            hotel_total_usd=round(params.hotel_total_usd, 2),
            food_and_activities_usd=food_and_activities,
            contingency_usd=contingency,
            estimated_grand_total_usd=grand_total,
            per_traveler_usd=per_traveler,
            target_budget_usd=params.target_budget_usd,
            within_budget=within_budget,
            variance_usd=variance,
            optimization_tip=optimization_tip,
        ).model_dump(mode="json")
