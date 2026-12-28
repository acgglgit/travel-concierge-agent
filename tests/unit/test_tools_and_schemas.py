"""Unit tests for strict tool schemas, descriptive naming, docstrings, and guided errors."""

from __future__ import annotations

import inspect
import unittest

from tests._adk_test_stubs import install_stubs_if_missing

install_stubs_if_missing()

from travel_concierge.schemas.models import export_all_json_schemas  # noqa: E402
from travel_concierge.tools import (  # noqa: E402
    calculate_trip_budget_breakdown,
    cancel_confirmed_travel_reservation,
    confirm_and_book_flight_reservation,
    confirm_and_book_hotel_reservation,
    fetch_destination_weather_advisory,
    retrieve_traveler_preference_profile,
    save_traveler_preference_note,
    search_available_flights,
    search_boutique_hotels,
)


class TestToolsAndSchemas(unittest.TestCase):
    def test_all_tools_have_comprehensive_docstrings_and_specific_names(self) -> None:
        tools = [
            search_available_flights,
            search_boutique_hotels,
            fetch_destination_weather_advisory,
            calculate_trip_budget_breakdown,
            retrieve_traveler_preference_profile,
            save_traveler_preference_note,
            confirm_and_book_flight_reservation,
            confirm_and_book_hotel_reservation,
            cancel_confirmed_travel_reservation,
        ]
        for fn in tools:
            doc = inspect.getdoc(fn) or ""
            self.assertIn("Args:", doc, f"{fn.__name__} missing Args section in docstring")
            self.assertIn("Returns:", doc, f"{fn.__name__} missing Returns section in docstring")
            self.assertGreaterEqual(
                len(fn.__name__.split("_")),
                3,
                f"{fn.__name__} should use descriptive verb-object naming",
            )

    def test_json_schemas_exported_with_strict_additional_properties(self) -> None:
        schemas = export_all_json_schemas()
        self.assertIn("FlightSearchInput", schemas)
        self.assertIn("ItineraryEvaluationReport", schemas)
        self.assertFalse(schemas["FlightSearchInput"].get("additionalProperties", True))

    def test_search_available_flights_success_and_pricing(self) -> None:
        result = search_available_flights(
            origin_airport="sfo",
            destination_airport="nrt",
            departure_date="2026-10-10",
            return_date="2026-10-15",
            cabin_class="economy",
            passengers=2,
            nonstop_only=True,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["total_matches"], 1)
        self.assertEqual(result["flights"][0]["flight_id"], "VC-101")
        self.assertEqual(result["flights"][0]["stops"], 0)
        self.assertAlmostEqual(
            result["flights"][0]["total_price_usd"],
            result["flights"][0]["price_per_passenger_usd"] * 2,
        )

    def test_search_available_flights_guided_error_on_inverted_dates(self) -> None:
        result = search_available_flights(
            origin_airport="SFO",
            destination_airport="NRT",
            departure_date="2026-10-15",
            return_date="2026-10-10",
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "SCHEMA_VALIDATION_ERROR")
        self.assertTrue(result["retryable"])
        self.assertIn("return_date", result["recovery_instructions"])

    def test_search_available_flights_guided_error_on_unsupported_airport(self) -> None:
        result = search_available_flights(
            origin_airport="SFO",
            destination_airport="ZZZ",
            departure_date="2026-10-10",
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "UNSUPPORTED_AIRPORT_CODE")
        self.assertIn("NRT", result["recovery_instructions"])

    def test_search_boutique_hotels_success_and_amenity_filtering(self) -> None:
        result = search_boutique_hotels(
            city_code="BCN",
            check_in_date="2026-05-01",
            check_out_date="2026-05-04",
            guests=2,
            required_amenities=["wifi", "accessible"],
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["nights"], 3)
        self.assertEqual(result["hotels"][0]["hotel_id"], "HTL-BCN-01")

    def test_search_boutique_hotels_guided_recovery_on_strict_filter(self) -> None:
        result = search_boutique_hotels(
            city_code="NRT",
            check_in_date="2026-10-10",
            check_out_date="2026-10-14",
            max_nightly_rate_usd=50.0,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "NO_HOTELS_MATCH_FILTERS")
        self.assertIn("max_nightly_rate_usd", result["recovery_instructions"])

    def test_weather_advisory_and_budget_breakdown(self) -> None:
        weather = fetch_destination_weather_advisory(city_code="NRT", travel_month=4)
        self.assertEqual(weather["status"], "success")
        self.assertEqual(weather["season_label"], "spring")

        budget = calculate_trip_budget_breakdown(
            flight_total_usd=820.0,
            hotel_total_usd=645.0,
            trip_days=4,
            travelers=1,
            daily_food_and_activity_usd_per_person=100.0,
            target_budget_usd=2200.0,
        )
        self.assertEqual(budget["status"], "success")
        self.assertTrue(budget["within_budget"])
        self.assertAlmostEqual(budget["estimated_grand_total_usd"], 2051.5, places=2)


if __name__ == "__main__":
    unittest.main()
