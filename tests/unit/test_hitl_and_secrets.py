"""Unit tests for Human-in-the-Loop (HITL) booking checkpoints and Secret Manager provider."""

from __future__ import annotations

import os
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

from tests._adk_test_stubs import install_stubs_if_missing

install_stubs_if_missing()

from travel_concierge.config.secrets import (  # noqa: E402
    SecretManagerProvider,
    SecretResolutionError,
)
from travel_concierge.config.settings import AppSettings  # noqa: E402
from travel_concierge.data.synthetic_catalog import get_reservation_ledger  # noqa: E402
from travel_concierge.tools.booking_tools import (  # noqa: E402
    cancel_confirmed_travel_reservation,
    confirm_and_book_flight_reservation,
    confirm_and_book_hotel_reservation,
)


@dataclass
class _StubConfirmation:
    confirmed: bool
    payload: dict[str, Any] | None = None


class _StubToolContext:
    def __init__(self, confirmation: _StubConfirmation | None = None) -> None:
        self.tool_confirmation = confirmation
        self.confirmation_requests: list[dict[str, Any]] = []

    def request_confirmation(
        self, *, hint: str, payload: dict[str, Any] | None = None
    ) -> None:
        self.confirmation_requests.append({"hint": hint, "payload": payload})


class TestHITLAndSecrets(unittest.TestCase):
    def setUp(self) -> None:
        get_reservation_ledger().clear()

    def test_flight_booking_requires_hitl_pause_approve_and_reject(self) -> None:
        # 1. First call pauses and requests human confirmation
        ctx_pause = _StubToolContext()
        paused = confirm_and_book_flight_reservation(
            flight_id="VC-101",
            departure_date="2026-10-10",
            traveler_alias="Alex Rivera",
            tool_context=ctx_pause,  # type: ignore[arg-type]
        )
        self.assertEqual(paused["status"], "pending_human_confirmation")
        self.assertIsNone(paused["reservation_code"])
        self.assertEqual(len(ctx_pause.confirmation_requests), 1)

        # 2. Human rejection aborts booking with $0 charge
        ctx_reject = _StubToolContext(confirmation=_StubConfirmation(confirmed=False))
        rejected = confirm_and_book_flight_reservation(
            flight_id="VC-101",
            departure_date="2026-10-10",
            traveler_alias="Alex Rivera",
            tool_context=ctx_reject,  # type: ignore[arg-type]
        )
        self.assertEqual(rejected["status"], "cancelled_by_human")
        self.assertEqual(rejected["total_charged_usd"], 0.0)

        # 3. Human approval commits reservation and supports HITL cancellation
        ctx_approve = _StubToolContext(confirmation=_StubConfirmation(confirmed=True))
        confirmed = confirm_and_book_flight_reservation(
            flight_id="VC-101",
            departure_date="2026-10-10",
            traveler_alias="Alex Rivera",
            tool_context=ctx_approve,  # type: ignore[arg-type]
        )
        self.assertEqual(confirmed["status"], "confirmed")
        code = confirmed["reservation_code"]
        self.assertTrue(code.startswith("VC-FLT"))

        # 4. Cancellation also enforces HITL pause then confirm
        ctx_cancel_pause = _StubToolContext()
        cancel_paused = cancel_confirmed_travel_reservation(
            reservation_code=code,
            cancellation_reason="Schedule shift",
            tool_context=ctx_cancel_pause,  # type: ignore[arg-type]
        )
        self.assertEqual(cancel_paused["status"], "pending_human_confirmation")

        ctx_cancel_ok = _StubToolContext(confirmation=_StubConfirmation(confirmed=True))
        cancelled = cancel_confirmed_travel_reservation(
            reservation_code=code,
            cancellation_reason="Schedule shift",
            tool_context=ctx_cancel_ok,  # type: ignore[arg-type]
        )
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(cancelled["refund_amount_usd"], 820.0)

    def test_hotel_booking_blocks_spend_cap_violation(self) -> None:
        ctx = _StubToolContext()
        result = confirm_and_book_hotel_reservation(
            hotel_id="HTL-CDG-01",
            check_in_date="2026-07-01",
            check_out_date="2026-07-25",  # 24 nights * $265 > $3500 cap
            guest_alias="Alex Rivera",
            tool_context=ctx,  # type: ignore[arg-type]
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "SPEND_LIMIT_EXCEEDED")
        self.assertEqual(len(ctx.confirmation_requests), 0)

    def test_secret_manager_provider_uses_gcp_secret_manager_and_caches(self) -> None:
        mock_client = MagicMock()
        mock_client.access_secret_version.return_value = SimpleNamespace(
            payload=SimpleNamespace(data=b"synthetic-sm-token-123")
        )
        cfg = AppSettings(use_secret_manager=True, gcp_project_id="sandbox-demo-proj")
        provider = SecretManagerProvider(settings=cfg, client=mock_client)

        first = provider.get_secret("voyagecraft-gemini-api-key")
        second = provider.get_secret("voyagecraft-gemini-api-key")
        self.assertEqual(first, "synthetic-sm-token-123")
        self.assertEqual(second, "synthetic-sm-token-123")
        mock_client.access_secret_version.assert_called_once()

    def test_secret_manager_provider_env_fallback_and_missing_error(self) -> None:
        cfg = AppSettings(use_secret_manager=False)
        provider = SecretManagerProvider(settings=cfg)

        with patch.dict(os.environ, {"SYNTHETIC_TEST_KEY": "env-val-99"}, clear=False):
            self.assertEqual(
                provider.get_secret("test-secret", env_var="SYNTHETIC_TEST_KEY"),
                "env-val-99",
            )

        with self.assertRaises(SecretResolutionError):
            provider.get_secret("missing-secret", env_var="DEFINITELY_UNSET_VAR_XYZ")


if __name__ == "__main__":
    unittest.main()
