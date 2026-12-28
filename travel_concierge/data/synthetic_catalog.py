"""100% synthetic flights, boutique hotels, weather profiles, and booking ledger.

All carriers, flight numbers, hotel names, prices, and reservations are
completely fictional and generated for educational demonstration only.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

DESTINATION_CITIES: dict[str, str] = {
    "SFO": "San Francisco, USA",
    "JFK": "New York, USA",
    "LAX": "Los Angeles, USA",
    "ORD": "Chicago, USA",
    "NRT": "Tokyo, Japan",
    "LHR": "London, United Kingdom",
    "CDG": "Paris, France",
    "BCN": "Barcelona, Spain",
    "FCO": "Rome, Italy",
    "SIN": "Singapore",
}

CABIN_PRICE_MULTIPLIERS: dict[str, float] = {
    "economy": 1.0,
    "premium_economy": 1.55,
    "business": 2.85,
}

SYNTHETIC_FLIGHTS: list[dict[str, Any]] = [
    {
        "flight_id": "VC-101",
        "airline": "VoyageCraft Air",
        "origin_airport": "SFO",
        "destination_airport": "NRT",
        "departure_time_local": "11:20",
        "arrival_time_local": "15:05+1",
        "duration_hours": 11.75,
        "stops": 0,
        "base_economy_usd": 820.0,
        "refundable": True,
        "seats_remaining": 14,
    },
    {
        "flight_id": "PH-204",
        "airline": "Pacific Horizon",
        "origin_airport": "SFO",
        "destination_airport": "NRT",
        "departure_time_local": "14:45",
        "arrival_time_local": "20:10+1",
        "duration_hours": 13.4,
        "stops": 1,
        "base_economy_usd": 640.0,
        "refundable": False,
        "seats_remaining": 8,
    },
    {
        "flight_id": "VC-112",
        "airline": "VoyageCraft Air",
        "origin_airport": "LAX",
        "destination_airport": "NRT",
        "departure_time_local": "12:15",
        "arrival_time_local": "16:30+1",
        "duration_hours": 12.25,
        "stops": 0,
        "base_economy_usd": 790.0,
        "refundable": True,
        "seats_remaining": 11,
    },
    {
        "flight_id": "ES-301",
        "airline": "EuroSkies Express",
        "origin_airport": "JFK",
        "destination_airport": "LHR",
        "departure_time_local": "19:30",
        "arrival_time_local": "07:45+1",
        "duration_hours": 7.25,
        "stops": 0,
        "base_economy_usd": 580.0,
        "refundable": True,
        "seats_remaining": 19,
    },
    {
        "flight_id": "NB-418",
        "airline": "Nordic Breeze",
        "origin_airport": "JFK",
        "destination_airport": "LHR",
        "departure_time_local": "21:10",
        "arrival_time_local": "11:20+1",
        "duration_hours": 9.15,
        "stops": 1,
        "base_economy_usd": 455.0,
        "refundable": False,
        "seats_remaining": 6,
    },
    {
        "flight_id": "ES-355",
        "airline": "EuroSkies Express",
        "origin_airport": "JFK",
        "destination_airport": "CDG",
        "departure_time_local": "18:40",
        "arrival_time_local": "08:05+1",
        "duration_hours": 7.4,
        "stops": 0,
        "base_economy_usd": 610.0,
        "refundable": True,
        "seats_remaining": 12,
    },
    {
        "flight_id": "VC-508",
        "airline": "VoyageCraft Air",
        "origin_airport": "SFO",
        "destination_airport": "BCN",
        "departure_time_local": "16:00",
        "arrival_time_local": "12:15+1",
        "duration_hours": 11.25,
        "stops": 0,
        "base_economy_usd": 740.0,
        "refundable": True,
        "seats_remaining": 9,
    },
    {
        "flight_id": "ES-522",
        "airline": "EuroSkies Express",
        "origin_airport": "JFK",
        "destination_airport": "BCN",
        "departure_time_local": "20:05",
        "arrival_time_local": "09:50+1",
        "duration_hours": 7.75,
        "stops": 0,
        "base_economy_usd": 560.0,
        "refundable": True,
        "seats_remaining": 15,
    },
    {
        "flight_id": "ES-610",
        "airline": "EuroSkies Express",
        "origin_airport": "ORD",
        "destination_airport": "FCO",
        "departure_time_local": "17:15",
        "arrival_time_local": "09:35+1",
        "duration_hours": 9.3,
        "stops": 0,
        "base_economy_usd": 675.0,
        "refundable": True,
        "seats_remaining": 10,
    },
    {
        "flight_id": "PH-790",
        "airline": "Pacific Horizon",
        "origin_airport": "SFO",
        "destination_airport": "SIN",
        "departure_time_local": "23:15",
        "arrival_time_local": "07:05+2",
        "duration_hours": 16.8,
        "stops": 0,
        "base_economy_usd": 940.0,
        "refundable": True,
        "seats_remaining": 7,
    },
]

SYNTHETIC_HOTELS: list[dict[str, Any]] = [
    {
        "hotel_id": "HTL-NRT-01",
        "name": "Kanso Garden Boutique Hotel",
        "city_code": "NRT",
        "city_name": "Tokyo, Japan",
        "neighborhood": "Aoyama",
        "star_rating": 4.7,
        "nightly_rate_usd": 215.0,
        "amenities": ["wifi", "breakfast", "quiet_rooms", "accessible", "transit_pass_desk"],
        "free_cancellation": True,
        "sustainability_certified": True,
    },
    {
        "hotel_id": "HTL-NRT-02",
        "name": "Sumida River Modern Ryokan",
        "city_code": "NRT",
        "city_name": "Tokyo, Japan",
        "neighborhood": "Asakusa",
        "star_rating": 4.4,
        "nightly_rate_usd": 155.0,
        "amenities": ["wifi", "breakfast", "onsen_bath", "laundry"],
        "free_cancellation": True,
        "sustainability_certified": False,
    },
    {
        "hotel_id": "HTL-LHR-01",
        "name": "Bloomsbury Lantern House",
        "city_code": "LHR",
        "city_name": "London, United Kingdom",
        "neighborhood": "Bloomsbury",
        "star_rating": 4.6,
        "nightly_rate_usd": 240.0,
        "amenities": ["wifi", "breakfast", "gym", "accessible", "concierge"],
        "free_cancellation": True,
        "sustainability_certified": True,
    },
    {
        "hotel_id": "HTL-CDG-01",
        "name": "Atelier Marais Courtyard Hotel",
        "city_code": "CDG",
        "city_name": "Paris, France",
        "neighborhood": "Le Marais",
        "star_rating": 4.8,
        "nightly_rate_usd": 265.0,
        "amenities": ["wifi", "breakfast", "courtyard", "accessible"],
        "free_cancellation": True,
        "sustainability_certified": True,
    },
    {
        "hotel_id": "HTL-BCN-01",
        "name": "Casa Soler Eixample Suites",
        "city_code": "BCN",
        "city_name": "Barcelona, Spain",
        "neighborhood": "Eixample",
        "star_rating": 4.5,
        "nightly_rate_usd": 185.0,
        "amenities": ["wifi", "breakfast", "rooftop_terrace", "gym", "accessible"],
        "free_cancellation": True,
        "sustainability_certified": True,
    },
    {
        "hotel_id": "HTL-BCN-02",
        "name": "Barceloneta Breeze Inn",
        "city_code": "BCN",
        "city_name": "Barcelona, Spain",
        "neighborhood": "Barceloneta",
        "star_rating": 3.9,
        "nightly_rate_usd": 128.0,
        "amenities": ["wifi", "beach_access", "bike_rental"],
        "free_cancellation": False,
        "sustainability_certified": False,
    },
    {
        "hotel_id": "HTL-FCO-01",
        "name": "Piazza Verde Terrace Hotel",
        "city_code": "FCO",
        "city_name": "Rome, Italy",
        "neighborhood": "Monti",
        "star_rating": 4.6,
        "nightly_rate_usd": 205.0,
        "amenities": ["wifi", "breakfast", "rooftop_terrace", "accessible"],
        "free_cancellation": True,
        "sustainability_certified": True,
    },
    {
        "hotel_id": "HTL-SIN-01",
        "name": "Orchid Canopy Eco-Suites",
        "city_code": "SIN",
        "city_name": "Singapore",
        "neighborhood": "Tiong Bahru",
        "star_rating": 4.7,
        "nightly_rate_usd": 230.0,
        "amenities": ["wifi", "breakfast", "pool", "gym", "accessible"],
        "free_cancellation": True,
        "sustainability_certified": True,
    },
]

SYNTHETIC_WEATHER: dict[str, dict[str, dict[str, Any]]] = {
    "NRT": {
        "spring": {
            "avg_high_c": 19,
            "avg_low_c": 10,
            "precip": 30,
            "summary": "Mild cherry-blossom season with crisp evenings and occasional showers.",
            "packing": ["light layered jacket", "compact umbrella", "comfortable walking shoes"],
        },
        "summer": {
            "avg_high_c": 30,
            "avg_low_c": 23,
            "precip": 45,
            "summary": "Warm and humid with brief afternoon rain showers.",
            "packing": ["breathable cotton layers", "refillable water bottle", "UV umbrella"],
        },
        "autumn": {
            "avg_high_c": 20,
            "avg_low_c": 12,
            "precip": 25,
            "summary": "Clear skies, comfortable temperatures, and vibrant autumn foliage.",
            "packing": ["mid-weight cardigan", "comfortable walking shoes", "light scarf"],
        },
        "winter": {
            "avg_high_c": 10,
            "avg_low_c": 2,
            "precip": 15,
            "summary": "Crisp, sunny, dry winter days with chilly mornings.",
            "packing": ["insulated coat", "thermal base layer", "gloves"],
        },
    },
    "LHR": {
        "spring": {
            "avg_high_c": 15,
            "avg_low_c": 7,
            "precip": 40,
            "summary": "Changeable spring weather with sunny spells and light drizzle.",
            "packing": ["waterproof trench coat", "layering sweater", "water-resistant boots"],
        },
        "summer": {
            "avg_high_c": 23,
            "avg_low_c": 14,
            "precip": 25,
            "summary": "Pleasant warm days and long daylight hours.",
            "packing": ["light jacket for evenings", "sunglasses", "compact umbrella"],
        },
        "autumn": {
            "avg_high_c": 15,
            "avg_low_c": 8,
            "precip": 45,
            "summary": "Cool and breezy with frequent light rain.",
            "packing": ["rainproof jacket", "wool scarf", "comfortable walking shoes"],
        },
        "winter": {
            "avg_high_c": 8,
            "avg_low_c": 3,
            "precip": 50,
            "summary": "Cold, overcast, and damp winter climate.",
            "packing": ["warm waterproof coat", "knit hat", "waterproof shoes"],
        },
    },
    "CDG": {
        "spring": {
            "avg_high_c": 17,
            "avg_low_c": 8,
            "precip": 35,
            "summary": "Mild café weather with occasional spring showers.",
            "packing": ["light trench coat", "scarf", "walking shoes"],
        },
        "summer": {
            "avg_high_c": 26,
            "avg_low_c": 16,
            "precip": 20,
            "summary": "Warm, bright days ideal for outdoor promenades.",
            "packing": ["breathable outfits", "sun hat", "light evening wrap"],
        },
        "autumn": {
            "avg_high_c": 16,
            "avg_low_c": 9,
            "precip": 35,
            "summary": "Crisp golden afternoons and cool evenings.",
            "packing": ["medium coat", "umbrella", "layered knitwear"],
        },
        "winter": {
            "avg_high_c": 7,
            "avg_low_c": 2,
            "precip": 40,
            "summary": "Chilly winter atmosphere with occasional mist.",
            "packing": ["heavy overcoat", "gloves", "warm boots"],
        },
    },
    "BCN": {
        "spring": {
            "avg_high_c": 20,
            "avg_low_c": 12,
            "precip": 20,
            "summary": "Sunny Mediterranean spring with mild coastal breezes.",
            "packing": ["light jacket", "sunglasses", "breathable walking shoes"],
        },
        "summer": {
            "avg_high_c": 29,
            "avg_low_c": 22,
            "precip": 10,
            "summary": "Hot, sunny beach weather with warm evenings.",
            "packing": ["linen shirts", "high-SPF sunscreen", "swimwear"],
        },
        "autumn": {
            "avg_high_c": 22,
            "avg_low_c": 15,
            "precip": 25,
            "summary": "Warm early autumn turning mild with brief coastal rains.",
            "packing": ["light rain shell", "layered tops", "comfortable sandals or sneakers"],
        },
        "winter": {
            "avg_high_c": 14,
            "avg_low_c": 7,
            "precip": 20,
            "summary": "Mild, mostly sunny winter with cool nights.",
            "packing": ["light wool coat", "scarf", "comfortable walking shoes"],
        },
    },
    "FCO": {
        "spring": {
            "avg_high_c": 21,
            "avg_low_c": 11,
            "precip": 20,
            "summary": "Pleasant sunny weather ideal for walking tours.",
            "packing": ["light jacket", "sunglasses", "cushioned shoes for cobblestones"],
        },
        "summer": {
            "avg_high_c": 31,
            "avg_low_c": 20,
            "precip": 10,
            "summary": "Hot and dry Mediterranean summer.",
            "packing": ["breathable fabrics", "sun hat", "refillable water bottle"],
        },
        "autumn": {
            "avg_high_c": 22,
            "avg_low_c": 13,
            "precip": 30,
            "summary": "Warm days and occasional autumn thunderstorms.",
            "packing": ["compact umbrella", "light cardigan", "walking shoes"],
        },
        "winter": {
            "avg_high_c": 13,
            "avg_low_c": 5,
            "precip": 35,
            "summary": "Cool, crisp winter with sunny midday breaks.",
            "packing": ["medium-weight coat", "umbrella", "warm layers"],
        },
    },
    "SIN": {
        "spring": {
            "avg_high_c": 32,
            "avg_low_c": 25,
            "precip": 50,
            "summary": "Tropical warmth year-round with brief afternoon showers.",
            "packing": ["lightweight breathable clothes", "compact umbrella", "sunglasses"],
        },
        "summer": {
            "avg_high_c": 31,
            "avg_low_c": 25,
            "precip": 45,
            "summary": "Warm tropical climate with indoor air-conditioning contrast.",
            "packing": ["light cardigan for AC", "breathable clothes", "umbrella"],
        },
        "autumn": {
            "avg_high_c": 31,
            "avg_low_c": 25,
            "precip": 55,
            "summary": "Humid tropical season with short passing thunderstorms.",
            "packing": ["quick-dry fabrics", "compact umbrella", "comfortable sandals"],
        },
        "winter": {
            "avg_high_c": 30,
            "avg_low_c": 24,
            "precip": 65,
            "summary": "Northeast monsoon season with warm temperatures and frequent rain.",
            "packing": ["waterproof rain poncho", "quick-dry shoes", "light breathable wear"],
        },
    },
}


def month_to_season(month: int) -> str:
    """Map calendar month (1-12) to northern hemisphere season bucket."""
    if month in (3, 4, 5):
        return "spring"
    if month in (6, 7, 8):
        return "summer"
    if month in (9, 10, 11):
        return "autumn"
    return "winter"


@dataclass
class ReservationRecord:
    """In-memory synthetic booking record for demo and testing."""

    reservation_code: str
    item_type: str
    item_id: str
    traveler_alias: str
    total_usd: float
    refundable: bool
    summary: str
    status: str = "confirmed"


class SyntheticReservationLedger:
    """Deterministic synthetic ledger storing confirmed and cancelled demo bookings."""

    def __init__(self) -> None:
        self._records: dict[str, ReservationRecord] = {}

    def create_reservation(
        self,
        *,
        item_type: str,
        item_id: str,
        traveler_alias: str,
        total_usd: float,
        refundable: bool,
        summary: str,
    ) -> ReservationRecord:
        prefix = "FLT" if item_type == "flight" else "HTL"
        digest = hashlib.sha256(
            f"{item_type}:{item_id}:{traveler_alias}:{total_usd}:{len(self._records)}".encode()
        ).hexdigest()[:6].upper()
        code = f"VC-{prefix}{digest}"
        record = ReservationRecord(
            reservation_code=code,
            item_type=item_type,
            item_id=item_id,
            traveler_alias=traveler_alias,
            total_usd=round(total_usd, 2),
            refundable=refundable,
            summary=summary,
            status="confirmed",
        )
        self._records[code] = record
        return record

    def get(self, reservation_code: str) -> ReservationRecord | None:
        return self._records.get(reservation_code.upper())

    def cancel(self, reservation_code: str) -> ReservationRecord | None:
        record = self._records.get(reservation_code.upper())
        if record is None:
            return None
        record.status = "cancelled"
        return record

    def clear(self) -> None:
        self._records.clear()


_GLOBAL_LEDGER = SyntheticReservationLedger()


def get_reservation_ledger() -> SyntheticReservationLedger:
    """Return the process-wide synthetic reservation ledger."""
    return _GLOBAL_LEDGER
