"""OpenTelemetry distributed tracing configuration for end-to-end request spans.

Links user queries through root coordination, parallel research specialists,
LLM model calls, tool executions, and asynchronous background memory
consolidation tasks (via OTel Span ``Link``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from travel_concierge.config.settings import AppSettings, get_settings

_TRACING_CONFIGURED = False


class _NoOpSpan:
    """Fallback span used only when opentelemetry-api is not installed."""

    def set_attribute(self, key: str, value: Any) -> None:
        return None

    def add_event(self, name: str, attributes: dict[str, Any] | None = None) -> None:
        return None

    def record_exception(self, exc: BaseException) -> None:
        return None

    def set_status(self, status: Any) -> None:
        return None

    def get_span_context(self) -> Any:
        return None


class _NoOpTracer:
    """Fallback tracer used only when opentelemetry-api is not installed."""

    @contextmanager
    def start_as_current_span(
        self,
        name: str,
        *,
        attributes: dict[str, Any] | None = None,
        links: list[Any] | None = None,
    ) -> Iterator[_NoOpSpan]:
        yield _NoOpSpan()


def configure_tracing(
    settings: AppSettings | None = None,
    *,
    span_exporter: Any | None = None,
    force_reconfigure: bool = False,
) -> bool:
    """Configure the global OpenTelemetry ``TracerProvider`` and span exporter.

    Exporter priority:
    1. Explicitly injected ``span_exporter`` (e.g., ``InMemorySpanExporter`` in tests).
    2. OTLP HTTP exporter when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set.
    3. Google Cloud Trace exporter when ``ENABLE_CLOUD_TRACE=true``.
    4. No external exporter (traces stay active in-process for trace/span ID correlation).

    Returns:
        ``True`` if OpenTelemetry SDK was configured; ``False`` if unavailable/disabled.
    """
    global _TRACING_CONFIGURED
    cfg = settings or get_settings()
    if not cfg.enable_otel_tracing:
        return False
    if _TRACING_CONFIGURED and not force_reconfigure:
        return True

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
    except ImportError:
        return False

    resource = Resource.create(
        {
            "service.name": cfg.otel_service_name,
            "service.version": "1.0.0",
            "deployment.environment": cfg.app_env,
        }
    )
    provider = TracerProvider(resource=resource)

    exporter = span_exporter
    use_simple_processor = span_exporter is not None

    if exporter is None and cfg.otel_exporter_otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=cfg.otel_exporter_otlp_endpoint)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("OTLP exporter unavailable; continuing without it.")
    elif exporter is None and cfg.enable_cloud_trace and cfg.gcp_project_id:
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            exporter = CloudTraceSpanExporter(project_id=cfg.gcp_project_id)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "Cloud Trace exporter unavailable; continuing without it."
            )

    if exporter is not None:
        processor = (
            SimpleSpanProcessor(exporter)
            if use_simple_processor
            else BatchSpanProcessor(exporter)
        )
        provider.add_span_processor(processor)

    trace.set_tracer_provider(provider)
    _TRACING_CONFIGURED = True
    return True


def get_tracer(instrumentation_name: str = "travel_concierge") -> Any:
    """Return an OpenTelemetry tracer (or a safe no-op tracer if OTel is missing)."""
    try:
        from opentelemetry import trace

        return trace.get_tracer(instrumentation_name, "1.0.0")
    except ImportError:
        return _NoOpTracer()


def get_current_span_context() -> Any | None:
    """Return the active OpenTelemetry ``SpanContext`` for async span linking."""
    try:
        from opentelemetry import trace

        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx is not None and getattr(ctx, "is_valid", False):
            return ctx
    except ImportError:
        return None
    return None


def build_span_link(span_context: Any | None) -> list[Any]:
    """Create a single-element OTel ``Link`` list from a captured parent ``SpanContext``."""
    if span_context is None:
        return []
    try:
        from opentelemetry.trace import Link

        return [Link(span_context)]
    except ImportError:
        return []


def get_current_trace_ids() -> dict[str, str | None]:
    """Extract hex ``trace_id`` and ``span_id`` from the active OpenTelemetry span."""
    ctx = get_current_span_context()
    if ctx is None:
        return {"trace_id": None, "span_id": None}
    return {
        "trace_id": f"{ctx.trace_id:032x}",
        "span_id": f"{ctx.span_id:016x}",
    }
