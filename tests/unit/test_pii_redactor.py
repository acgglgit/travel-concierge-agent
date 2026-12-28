"""Unit tests for PII redaction (local + Cloud DLP mock) and structured JSON logging."""

from __future__ import annotations

import json
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from travel_concierge.config.settings import AppSettings
from travel_concierge.observability.logging_config import StructuredJsonFormatter
from travel_concierge.observability.pii_redactor import PIIRedactor


class TestPIIRedactorAndLogging(unittest.TestCase):
    def test_redacts_email_phone_ssn_passport_and_luhn_card(self) -> None:
        redactor = PIIRedactor(settings=AppSettings(enable_cloud_dlp=False))
        # Synthetic Luhn-valid test number (standard RFC/Stripe-style test prefix 4242...)
        raw = (
            "Traveler email is alex.rivera@example.test, phone 415-555-0199, "
            "SSN 123-45-6789, Passport #AB987654, card 4242-4242-4242-4242."
        )
        report = redactor.redact_text_with_report(raw)

        self.assertNotIn("alex.rivera@example.test", report.redacted_text)
        self.assertNotIn("415-555-0199", report.redacted_text)
        self.assertNotIn("123-45-6789", report.redacted_text)
        self.assertNotIn("AB987654", report.redacted_text)
        self.assertNotIn("4242-4242-4242-4242", report.redacted_text)
        self.assertIn("[REDACTED_EMAIL]", report.redacted_text)
        self.assertIn("[REDACTED_PHONE]", report.redacted_text)
        self.assertIn("[REDACTED_SSN]", report.redacted_text)
        self.assertIn("[REDACTED_PASSPORT]", report.redacted_text)
        self.assertIn("[REDACTED_CREDIT_CARD]", report.redacted_text)
        self.assertGreaterEqual(report.redaction_count, 5)

    def test_redacts_nested_payload_sensitive_keys(self) -> None:
        redactor = PIIRedactor(settings=AppSettings(enable_cloud_dlp=False))
        payload = {
            "traveler_alias": "Alex Rivera",
            "api_key": "synthetic-secret-value",
            "access_token": "synthetic-bearer-xyz",
            "total_tokens": 512,
            "nested": {
                "notes": "reach me at test@example.test",
                "passport_number": "X9988776",
            },
        }
        scrubbed = redactor.redact_payload(payload)
        self.assertEqual(scrubbed["traveler_alias"], "Alex Rivera")
        self.assertEqual(scrubbed["api_key"], "[REDACTED_SENSITIVE_FIELD]")
        self.assertEqual(scrubbed["access_token"], "[REDACTED_SENSITIVE_FIELD]")
        self.assertEqual(scrubbed["total_tokens"], 512)
        self.assertEqual(scrubbed["nested"]["passport_number"], "[REDACTED_SENSITIVE_FIELD]")
        self.assertIn("[REDACTED_EMAIL]", scrubbed["nested"]["notes"])

    def test_cloud_dlp_integration_when_enabled(self) -> None:
        mock_dlp = MagicMock()
        mock_dlp.deidentify_content.return_value = SimpleNamespace(
            item=SimpleNamespace(value="Email [EMAIL_ADDRESS]")
        )
        cfg = AppSettings(enable_cloud_dlp=True, gcp_project_id="demo-sandbox-proj")
        redactor = PIIRedactor(settings=cfg, dlp_client=mock_dlp)
        report = redactor.redact_text_with_report("Email alex@example.test")

        self.assertTrue(report.used_cloud_dlp)
        self.assertEqual(report.redacted_text, "Email [EMAIL_ADDRESS]")
        mock_dlp.deidentify_content.assert_called_once()

    def test_structured_json_formatter_emits_valid_redacted_json(self) -> None:
        formatter = StructuredJsonFormatter(
            redactor=PIIRedactor(settings=AppSettings(enable_cloud_dlp=False))
        )
        record = logging.LogRecord(
            name="travel_concierge.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Booking intent for alex@example.test",
            args=(),
            exc_info=None,
        )
        record.event_type = "tool_intent"
        record.structured_fields = {"email": "alex@example.test", "cvv": "999"}

        serialized = formatter.format(record)
        parsed = json.loads(serialized)
        self.assertEqual(parsed["severity"], "INFO")
        self.assertEqual(parsed["event_type"], "tool_intent")
        self.assertNotIn("alex@example.test", parsed["message"])
        self.assertEqual(parsed["metadata"]["cvv"], "[REDACTED_SENSITIVE_FIELD]")


if __name__ == "__main__":
    unittest.main()
