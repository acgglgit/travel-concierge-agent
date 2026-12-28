"""Strictly synthetic travel inventory for VoyageCraft Travel Concierge."""

from travel_concierge.data.synthetic_catalog import (
    DESTINATION_CITIES,
    SYNTHETIC_FLIGHTS,
    SYNTHETIC_HOTELS,
    SYNTHETIC_WEATHER,
    SyntheticReservationLedger,
    get_reservation_ledger,
)

__all__ = [
    "DESTINATION_CITIES",
    "SYNTHETIC_FLIGHTS",
    "SYNTHETIC_HOTELS",
    "SYNTHETIC_WEATHER",
    "SyntheticReservationLedger",
    "get_reservation_ledger",
]
