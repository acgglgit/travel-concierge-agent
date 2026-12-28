"""Flight and boutique hotel discovery tools with strict Pydantic validation.

All returned records come from VoyageCraft's synthetic catalog and return
guided error payloads with actionable recovery instructions on any validation
or domain failure.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from travel_concierge.data.synthetic_catalog import (
    CABIN_PRICE_MULTIPLIERS,
    DESTINATION_CITIES,
    SYNTHETIC_FLIGHTS,
    SYNTHETIC_HOTELS,
)
from travel_concierge.observability.tracing import get_tracer
from travel_concierge.schemas.models import (
    SUPPORTED_IATA_CODES,
    FlightOption,
    FlightSearchInput,
    FlightSearchOutput,
    HotelOption,
    HotelSearchInput,
    HotelSearchOutput,
    ToolErrorResponse,
)

tracer = get_tracer("travel_concierge.tools.search")


def _validation_error_response(
    exc: ValidationError, *, recovery_instructions: str, suggested_next_action: str
) -> dict[str, Any]:
    invalid_fields = [
        ".".join(str(part) for part in err.get("loc", ()))
        for err in exc.errors()
        if err.get("loc")
    ]
    details = "; ".join(err.get("msg", "Invalid argument") for err in exc.errors())
    return ToolErrorResponse(
        error_code="SCHEMA_VALIDATION_ERROR",
        message=f"Tool arguments failed strict schema validation: {details}",
        recovery_instructions=recovery_instructions,
        retryable=True,
        suggested_next_action=suggested_next_action,
        invalid_fields=invalid_fields,
    ).model_dump(mode="json")


def search_available_flights(
    origin_airport: str,
    destination_airport: str,
    departure_date: str,
    return_date: str | None = None,
    cabin_class: str = "economy",
    passengers: int = 1,
    max_price_usd: float | None = None,
    nonstop_only: bool = False,
) -> dict[str, Any]:
    """Search VoyageCraft's synthetic flight catalog for available routes and fares.

    Use this tool whenever a traveler asks for flight options, schedules, or airfare
    estimates between two supported airports. Do NOT invent flight IDs or fares.

    Args:
        origin_airport: 3-letter IATA origin airport code (e.g., 'SFO', 'JFK', 'LAX', 'ORD').
        destination_airport: 3-letter IATA destination airport code (e.g., 'NRT', 'LHR',
            'CDG', 'BCN', 'FCO', 'SIN').
        departure_date: Outbound departure date in strict ISO-8601 format 'YYYY-MM-DD'.
        return_date: Optional return date in 'YYYY-MM-DD' format; must be strictly after
            ``departure_date``. Omit for one-way searches.
        cabin_class: Desired cabin class: 'economy', 'premium_economy', or 'business'.
            Defaults to 'economy'.
        passengers: Total number of travelers (integer from 1 to 9). Defaults to 1.
        max_price_usd: Optional maximum fare ceiling per passenger in USD (positive float).
        nonstop_only: If True, returns only direct flights with zero stops. Defaults to False.

    Returns:
        A JSON-serializable dictionary matching ``FlightSearchOutput`` when successful
        (containing ``status='success'``, ``total_matches``, and ``flights`` list with
        exact ``flight_id`` and USD totals), or ``ToolErrorResponse`` (``status='error'``)
        containing explicit ``recovery_instructions`` and ``suggested_next_action``.
    """
    with tracer.start_as_current_span(
        "tool.search_available_flights",
        attributes={
            "travel.origin": origin_airport,
            "travel.destination": destination_airport,
            "travel.cabin_class": cabin_class,
        },
    ):
        try:
            params = FlightSearchInput(
                origin_airport=origin_airport,
                destination_airport=destination_airport,
                departure_date=departure_date,  # type: ignore[arg-type]
                return_date=return_date,  # type: ignore[arg-type]
                cabin_class=cabin_class,  # type: ignore[arg-type]
                passengers=passengers,
                max_price_usd=max_price_usd,
                nonstop_only=nonstop_only,
            )
        except ValidationError as exc:
            return _validation_error_response(
                exc,
                recovery_instructions=(
                    "Correct the invalid parameter(s) using 3-letter IATA codes "
                    f"({', '.join(SUPPORTED_IATA_CODES)}), ISO-8601 dates ('YYYY-MM-DD') "
                    "with return_date after departure_date, cabin_class in "
                    "['economy', 'premium_economy', 'business'], and passengers in 1..9."
                ),
                suggested_next_action=(
                    "Retry search_available_flights with corrected arguments or ask the "
                    "traveler to clarify their dates and airport codes."
                ),
            )

        for field_name, code in (
            ("origin_airport", params.origin_airport),
            ("destination_airport", params.destination_airport),
        ):
            if code not in DESTINATION_CITIES:
                return ToolErrorResponse(
                    error_code="UNSUPPORTED_AIRPORT_CODE",
                    message=(
                        f"Airport code '{code}' is not available in the synthetic demo catalog."
                    ),
                    recovery_instructions=(
                        "Supported synthetic airport codes are: "
                        f"{', '.join(sorted(DESTINATION_CITIES))}. "
                        "Explain this catalog limitation clearly and offer a nearby supported hub."
                    ),
                    retryable=True,
                    suggested_next_action=(
                        "Ask the traveler if they would like to search from/to one of the "
                        f"supported synthetic hubs: {', '.join(sorted(DESTINATION_CITIES))}."
                    ),
                    invalid_fields=[field_name],
                ).model_dump(mode="json")

        multiplier = CABIN_PRICE_MULTIPLIERS[params.cabin_class]
        round_trip_factor = 1.85 if params.return_date is not None else 1.0

        matches: list[FlightOption] = []
        route_exists = False
        for row in SYNTHETIC_FLIGHTS:
            if (
                row["origin_airport"] == params.origin_airport
                and row["destination_airport"] == params.destination_airport
            ):
                route_exists = True
                if params.nonstop_only and row["stops"] > 0:
                    continue
                if row["seats_remaining"] < params.passengers:
                    continue
                per_pax = round(row["base_economy_usd"] * multiplier * round_trip_factor, 2)
                if params.max_price_usd is not None and per_pax > params.max_price_usd:
                    continue
                matches.append(
                    FlightOption(
                        flight_id=row["flight_id"],
                        airline=row["airline"],
                        origin_airport=row["origin_airport"],
                        destination_airport=row["destination_airport"],
                        departure_date=params.departure_date.isoformat(),
                        departure_time_local=row["departure_time_local"],
                        arrival_time_local=row["arrival_time_local"],
                        duration_hours=row["duration_hours"],
                        stops=row["stops"],
                        cabin_class=params.cabin_class,
                        price_per_passenger_usd=per_pax,
                        total_price_usd=round(per_pax * params.passengers, 2),
                        refundable=row["refundable"],
                        seats_remaining=row["seats_remaining"],
                    )
                )

        if not matches:
            if not route_exists:
                available_origins = sorted(
                    {
                        f["origin_airport"]
                        for f in SYNTHETIC_FLIGHTS
                        if f["destination_airport"] == params.destination_airport
                    }
                )
                return ToolErrorResponse(
                    error_code="ROUTE_NOT_SERVED",
                    message=(
                        f"No synthetic flights operate directly between "
                        f"{params.origin_airport} and {params.destination_airport}."
                    ),
                    recovery_instructions=(
                        f"Destination {params.destination_airport} is currently served from: "
                        f"{', '.join(available_origins) or 'no hubs in catalog'}. "
                        "Retry search_available_flights using one of those origin hubs or "
                        "suggest an alternate supported destination."
                    ),
                    retryable=True,
                    suggested_next_action=(
                        f"Offer the traveler a departure from {', '.join(available_origins)} "
                        "or ask if they prefer a different destination."
                    ),
                ).model_dump(mode="json")

            return ToolErrorResponse(
                error_code="NO_FLIGHTS_MATCH_FILTERS",
                message=(
                    f"Flights exist on {params.origin_airport}->{params.destination_airport}, "
                    "but none matched the applied price, nonstop, or seat filters."
                ),
                recovery_instructions=(
                    "Relax max_price_usd, set nonstop_only=False, or downgrade cabin_class "
                    "to 'economy' and retry search_available_flights."
                ),
                retryable=True,
                suggested_next_action=(
                    "Re-run search_available_flights with relaxed filters and present the "
                    "closest trade-offs transparently to the traveler."
                ),
            ).model_dump(mode="json")

        matches.sort(key=lambda item: (item.total_price_usd, item.duration_hours))
        return FlightSearchOutput(
            origin_airport=params.origin_airport,
            destination_airport=params.destination_airport,
            departure_date=params.departure_date.isoformat(),
            return_date=params.return_date.isoformat() if params.return_date else None,
            passengers=params.passengers,
            total_matches=len(matches),
            flights=matches,
        ).model_dump(mode="json")


def search_boutique_hotels(
    city_code: str,
    check_in_date: str,
    check_out_date: str,
    guests: int = 1,
    max_nightly_rate_usd: float | None = None,
    min_star_rating: float = 3.0,
    required_amenities: list[str] | None = None,
) -> dict[str, Any]:
    """Search VoyageCraft's synthetic boutique hotel inventory for a destination city.

    Use this tool to retrieve real synthetic ``hotel_id`` records, nightly rates,
    total stay pricing, cancellation terms, and verified amenities.

    Args:
        city_code: 3-letter destination city/airport code (e.g., 'NRT', 'LHR', 'CDG',
            'BCN', 'FCO', 'SIN').
        check_in_date: Check-in date in strict ISO-8601 format 'YYYY-MM-DD'.
        check_out_date: Check-out date in 'YYYY-MM-DD' format; must be strictly after
            ``check_in_date`` and at most 30 nights later.
        guests: Number of guests staying (integer from 1 to 8). Defaults to 1.
        max_nightly_rate_usd: Optional nightly room budget ceiling in USD.
        min_star_rating: Minimum quality rating from 1.0 to 5.0. Defaults to 3.0.
        required_amenities: Optional list of amenity tags to require (e.g.,
            ['wifi', 'breakfast', 'accessible', 'gym']).

    Returns:
        A JSON-serializable dictionary matching ``HotelSearchOutput`` when matches are
        found, or ``ToolErrorResponse`` with actionable ``recovery_instructions``.
    """
    with tracer.start_as_current_span(
        "tool.search_boutique_hotels",
        attributes={"travel.city_code": city_code, "travel.guests": guests},
    ):
        try:
            params = HotelSearchInput(
                city_code=city_code,
                check_in_date=check_in_date,  # type: ignore[arg-type]
                check_out_date=check_out_date,  # type: ignore[arg-type]
                guests=guests,
                max_nightly_rate_usd=max_nightly_rate_usd,
                min_star_rating=min_star_rating,
                required_amenities=required_amenities or [],
            )
        except ValidationError as exc:
            return _validation_error_response(
                exc,
                recovery_instructions=(
                    "Ensure city_code is a 3-letter code, check_out_date is strictly after "
                    "check_in_date (<= 30 nights), guests is in 1..8, and min_star_rating is 1.0..5.0."
                ),
                suggested_next_action=(
                    "Retry search_boutique_hotels with corrected dates or ask the traveler "
                    "to confirm their check-in and check-out dates."
                ),
            )

        city_hotels = [h for h in SYNTHETIC_HOTELS if h["city_code"] == params.city_code]
        if not city_hotels:
            supported_cities = sorted({h["city_code"] for h in SYNTHETIC_HOTELS})
            return ToolErrorResponse(
                error_code="UNSUPPORTED_HOTEL_CITY",
                message=(
                    f"No synthetic boutique hotels are cataloged for city code '{params.city_code}'."
                ),
                recovery_instructions=(
                    "Supported synthetic hotel cities are: "
                    f"{', '.join(supported_cities)}. Retry with a supported destination code."
                ),
                retryable=True,
                suggested_next_action=(
                    f"Inform the traveler that demo hotel inventory covers {', '.join(supported_cities)}."
                ),
                invalid_fields=["city_code"],
            ).model_dump(mode="json")

        nights = (params.check_out_date - params.check_in_date).days
        guest_surcharge = 1.0 + max(0, params.guests - 2) * 0.15
        matches: list[HotelOption] = []
        for row in city_hotels:
            rate = round(row["nightly_rate_usd"] * guest_surcharge, 2)
            if params.max_nightly_rate_usd is not None and rate > params.max_nightly_rate_usd:
                continue
            if row["star_rating"] < params.min_star_rating:
                continue
            hotel_amenities = {a.lower() for a in row["amenities"]}
            if not set(params.required_amenities).issubset(hotel_amenities):
                continue
            matches.append(
                HotelOption(
                    hotel_id=row["hotel_id"],
                    name=row["name"],
                    city_code=row["city_code"],
                    city_name=row["city_name"],
                    neighborhood=row["neighborhood"],
                    star_rating=row["star_rating"],
                    nightly_rate_usd=rate,
                    total_stay_usd=round(rate * nights, 2),
                    nights=nights,
                    amenities=list(row["amenities"]),
                    free_cancellation=row["free_cancellation"],
                    sustainability_certified=row["sustainability_certified"],
                )
            )

        if not matches:
            available_amenities = sorted(
                {a for h in city_hotels for a in h["amenities"]}
            )
            return ToolErrorResponse(
                error_code="NO_HOTELS_MATCH_FILTERS",
                message=(
                    f"No hotels in {params.city_code} matched the nightly rate, rating, or "
                    "amenity constraints."
                ),
                recovery_instructions=(
                    "Retry search_boutique_hotels with max_nightly_rate_usd increased by 20% "
                    f"or drop optional amenities. Available amenities in {params.city_code}: "
                    f"{', '.join(available_amenities)}."
                ),
                retryable=True,
                suggested_next_action=(
                    "Broaden the search filters and clearly note any missing amenities to the traveler."
                ),
            ).model_dump(mode="json")

        matches.sort(key=lambda item: (-item.star_rating, item.nightly_rate_usd))
        return HotelSearchOutput(
            city_code=params.city_code,
            check_in_date=params.check_in_date.isoformat(),
            check_out_date=params.check_out_date.isoformat(),
            nights=nights,
            total_matches=len(matches),
            hotels=matches,
        ).model_dump(mode="json")
