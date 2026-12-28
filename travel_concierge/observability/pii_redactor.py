"""Active PII scrubbing pipeline for logging, guardrails, and memory persistence.

Supports two defense-in-depth layers:
1. Optional Google Cloud Sensitive Data Protection (Cloud DLP ``dlp_v2``) API
   de-identification when ``ENABLE_CLOUD_DLP=true`` and ``GOOGLE_CLOUD_PROJECT``
   is configured.
2. Always-on deterministic local scrubbing (compiled regexes + Luhn payment card
   validation + sensitive key masking) so PII is guaranteed to be redacted even
   in local development, tests, or if a remote DLP call is unavailable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from travel_concierge.config.settings import AppSettings, get_settings

DEFAULT_DLP_INFO_TYPES: list[str] = [
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "PASSPORT",
    "STREET_ADDRESS",
]

SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "access_token",
    "auth_token",
    "refresh_token",
    "bearer_token",
    "id_token",
    "authorization",
    "card_number",
    "credit_card",
    "cvv",
    "cvc",
    "ssn",
    "passport",
    "social_security",
)
EXACT_SENSITIVE_KEYS: frozenset[str] = frozenset({"token", "auth", "key"})

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PASSPORT_RE = re.compile(
    r"(?i)\b(?:passport(?:\s*(?:no|num|number|#))?[:\s#-]*)[A-Z0-9]{6,10}\b"
)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)"
)
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_API_KEY_RE = re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{35}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,})\b")


def _passes_luhn(digits: str) -> bool:
    """Validate candidate payment card numbers using the Luhn checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass(frozen=True)
class RedactionResult:
    """Result returned when redacting text, including counts of scrubbed findings."""

    redacted_text: str
    redaction_count: int
    redacted_categories: tuple[str, ...]
    used_cloud_dlp: bool = False


class PIIRedactor:
    """Scrubs sensitive PII and credentials from text and nested data structures."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        dlp_client: Any | None = None,
        info_types: list[str] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._dlp_client = dlp_client
        self._info_types = info_types or list(DEFAULT_DLP_INFO_TYPES)

    def _get_dlp_client(self) -> Any | None:
        """Lazily construct the Google Cloud DLP client if enabled."""
        if not (self._settings.enable_cloud_dlp and self._settings.gcp_project_id):
            return None
        if self._dlp_client is None:
            try:
                from google.cloud import dlp_v2

                self._dlp_client = dlp_v2.DlpServiceClient()
            except Exception:  # noqa: BLE001
                return None
        return self._dlp_client

    def _redact_via_cloud_dlp(self, text: str) -> tuple[str, bool]:
        """De-identify text using Google Cloud DLP ``deidentify_content``."""
        client = self._get_dlp_client()
        if client is None or not text:
            return text, False

        parent = f"projects/{self._settings.gcp_project_id}/locations/global"
        inspect_config = {
            "info_types": [{"name": info_type} for info_type in self._info_types]
        }
        deidentify_config: dict[str, Any] = {
            "info_type_transformations": {
                "transformations": [
                    {
                        "primitive_transformation": {
                            "replace_with_info_type_config": {}
                        }
                    }
                ]
            }
        }
        try:
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                }
            )
            return str(response.item.value), True
        except Exception:  # noqa: BLE001
            # Fail safe: always continue to local regex + Luhn scrubbing below.
            return text, False

    def redact_text_with_report(self, text: str) -> RedactionResult:
        """Scrub PII from a string and report every redacted category."""
        if not text:
            return RedactionResult(
                redacted_text=text,
                redaction_count=0,
                redacted_categories=(),
                used_cloud_dlp=False,
            )

        scrubbed, used_dlp = self._redact_via_cloud_dlp(text)
        categories: list[str] = []
        count = 0

        if used_dlp and scrubbed != text:
            categories.append("CLOUD_DLP")
            count += 1

        def _replace_card(match: re.Match[str]) -> str:
            nonlocal count
            raw = match.group(0)
            digits = re.sub(r"\D", "", raw)
            if _passes_luhn(digits):
                count += 1
                if "CREDIT_CARD" not in categories:
                    categories.append("CREDIT_CARD")
                return "[REDACTED_CREDIT_CARD]"
            return raw

        scrubbed = _CARD_CANDIDATE_RE.sub(_replace_card, scrubbed)

        pattern_specs = (
            ("API_KEY", _API_KEY_RE, "[REDACTED_SECRET]"),
            ("SSN", _SSN_RE, "[REDACTED_SSN]"),
            ("PASSPORT", _PASSPORT_RE, "[REDACTED_PASSPORT]"),
            ("EMAIL", _EMAIL_RE, "[REDACTED_EMAIL]"),
            ("PHONE", _PHONE_RE, "[REDACTED_PHONE]"),
        )
        for label, pattern, replacement in pattern_specs:
            scrubbed, hits = pattern.subn(replacement, scrubbed)
            if hits:
                count += hits
                categories.append(label)

        return RedactionResult(
            redacted_text=scrubbed,
            redaction_count=count,
            redacted_categories=tuple(categories),
            used_cloud_dlp=used_dlp,
        )

    def redact_text(self, text: str) -> str:
        """Return PII-scrubbed text."""
        return self.redact_text_with_report(text).redacted_text

    def redact_payload(self, payload: Any) -> Any:
        """Recursively scrub PII and secret keys from arbitrary JSON-like structures."""
        if isinstance(payload, str):
            return self.redact_text(payload)
        if isinstance(payload, dict):
            redacted: dict[str, Any] = {}
            for key, value in payload.items():
                key_str = str(key)
                lowered = key_str.lower()
                if lowered in EXACT_SENSITIVE_KEYS or any(
                    token in lowered for token in SENSITIVE_KEY_SUBSTRINGS
                ):
                    redacted[key_str] = "[REDACTED_SENSITIVE_FIELD]"
                else:
                    redacted[key_str] = self.redact_payload(value)
            return redacted
        if isinstance(payload, list):
            return [self.redact_payload(item) for item in payload]
        if isinstance(payload, tuple):
            return [self.redact_payload(item) for item in payload]
        return payload

    def contains_pii(self, text: str) -> bool:
        """Return ``True`` if unredacted PII or secret patterns are detected."""
        return self.redact_text_with_report(text).redaction_count > 0


_DEFAULT_REDACTOR: PIIRedactor | None = None


def get_pii_redactor() -> PIIRedactor:
    """Return the shared default ``PIIRedactor`` instance."""
    global _DEFAULT_REDACTOR
    if _DEFAULT_REDACTOR is None:
        _DEFAULT_REDACTOR = PIIRedactor()
    return _DEFAULT_REDACTOR
