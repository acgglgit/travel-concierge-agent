"""Structured JSON logging compatible with Google Cloud Logging and OpenTelemetry.

Automatically injects active OTel ``trace_id`` / ``span_id`` correlation fields
and scrubs every message and structured metadata dictionary through ``PIIRedactor``
before emitting single-line JSON to stdout.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from travel_concierge.config.settings import AppSettings, get_settings
from travel_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from travel_concierge.observability.tracing import get_current_trace_ids


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line Cloud Logging-compatible JSON with PII redaction."""

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or get_pii_redactor()

    def format(self, record: logging.LogRecord) -> str:
        trace_ids = get_current_trace_ids()
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": self._redactor.redact_text(record.getMessage()),
            "event_type": getattr(record, "event_type", "application_log"),
            "trace_id": getattr(record, "trace_id", None) or trace_ids["trace_id"],
            "span_id": getattr(record, "span_id", None) or trace_ids["span_id"],
        }

        structured_fields = getattr(record, "structured_fields", None)
        if isinstance(structured_fields, dict) and structured_fields:
            payload["metadata"] = self._redactor.redact_payload(structured_fields)

        if record.exc_info:
            payload["exception"] = self._redactor.redact_text(
                self.formatException(record.exc_info)
            )

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_structured_logging(
    settings: AppSettings | None = None,
    *,
    redactor: PIIRedactor | None = None,
) -> logging.Logger:
    """Configure the ``travel_concierge`` root logger to emit structured JSON."""
    cfg = settings or get_settings()
    logger = logging.getLogger("travel_concierge")
    logger.setLevel(getattr(logging, cfg.log_level, logging.INFO))
    logger.propagate = False

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter(redactor=redactor))
    logger.handlers = [handler]
    return logger


def get_structured_logger(name: str = "travel_concierge") -> logging.Logger:
    """Retrieve a structured JSON logger under the ``travel_concierge`` namespace."""
    root = logging.getLogger("travel_concierge")
    if not root.handlers:
        configure_structured_logging()
    return logging.getLogger(name)


def log_structured_event(
    logger: logging.Logger,
    *,
    level: int = logging.INFO,
    event_type: str,
    message: str,
    **fields: Any,
) -> None:
    """Emit a structured, PII-redacted JSON event with arbitrary metadata fields."""
    logger.log(
        level,
        message,
        extra={
            "event_type": event_type,
            "structured_fields": fields,
        },
    )
