"""Observability, OpenTelemetry tracing, and Intent-vs-Outcome audit ADK plugin.

Explicitly captures paired **Intent** (pre-execution) and **Outcome**
(post-execution) structured JSON logs with shared correlation IDs, latency
metrics, PII redaction, and graceful error recovery on unanticipated exceptions.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from travel_concierge.observability.logging_config import (
    get_structured_logger,
    log_structured_event,
)
from travel_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from travel_concierge.observability.tracing import get_tracer
from travel_concierge.schemas.models import ToolErrorResponse

logger = get_structured_logger(__name__)
tracer = get_tracer("travel_concierge.plugins.observability")


@dataclass
class _PendingAction:
    correlation_id: str
    action_type: str
    name: str
    agent_name: str
    started_monotonic: float
    intended_summary: dict[str, Any]


class ObservabilityAndAuditPlugin(BasePlugin):
    """Records paired intent-vs-outcome audit logs and OTel spans across all ADK hooks."""

    def __init__(self, *, redactor: PIIRedactor | None = None) -> None:
        super().__init__(name="voyagecraft_observability_audit")
        self._redactor = redactor or get_pii_redactor()
        self._in_flight: dict[str, _PendingAction] = {}
        self.audit_trail: list[dict[str, Any]] = []

    def _emit_audit(
        self,
        *,
        event_type: str,
        message: str,
        level: int = logging.INFO,
        **fields: Any,
    ) -> None:
        """Record a redacted audit entry and emit a structured JSON log event."""
        redacted_fields = self._redactor.redact_payload(fields)
        entry = {"event_type": event_type, **redacted_fields}
        self.audit_trail.append(entry)
        if len(self.audit_trail) > 500:
            self.audit_trail.pop(0)
        log_structured_event(
            logger,
            level=level,
            event_type=event_type,
            message=message,
            **redacted_fields,
        )

    def _tool_key(self, tool_name: str, tool_context: Any) -> str:
        inv_id = getattr(tool_context, "invocation_id", "default")
        agent_name = getattr(tool_context, "agent_name", "unknown")
        return f"tool:{inv_id}:{agent_name}:{tool_name}"

    def _agent_key(self, agent_name: str, callback_context: Any) -> str:
        inv_id = getattr(callback_context, "invocation_id", "default")
        return f"agent:{inv_id}:{agent_name}"

    def _model_key(self, callback_context: Any) -> str:
        inv_id = getattr(callback_context, "invocation_id", "default")
        agent_name = getattr(callback_context, "agent_name", "unknown")
        return f"model:{inv_id}:{agent_name}"

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> Any:
        agent_name = getattr(agent, "name", getattr(callback_context, "agent_name", "unknown"))
        correlation_id = uuid.uuid4().hex[:12]
        pending = _PendingAction(
            correlation_id=correlation_id,
            action_type="agent",
            name=agent_name,
            agent_name=agent_name,
            started_monotonic=time.monotonic(),
            intended_summary={"agent_name": agent_name},
        )
        self._in_flight[self._agent_key(agent_name, callback_context)] = pending

        self._emit_audit(
            event_type="agent_intent",
            message=f"Agent '{agent_name}' starting execution.",
            correlation_id=correlation_id,
            agent_name=agent_name,
            invocation_id=getattr(callback_context, "invocation_id", None),
        )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> Any:
        agent_name = getattr(agent, "name", getattr(callback_context, "agent_name", "unknown"))
        pending = self._in_flight.pop(self._agent_key(agent_name, callback_context), None)
        latency_ms = (
            round((time.monotonic() - pending.started_monotonic) * 1000, 2)
            if pending
            else None
        )
        correlation_id = pending.correlation_id if pending else uuid.uuid4().hex[:12]

        self._emit_audit(
            event_type="agent_outcome",
            message=f"Agent '{agent_name}' finished execution.",
            correlation_id=correlation_id,
            agent_name=agent_name,
            outcome_status="completed",
            latency_ms=latency_ms,
        )
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        agent_name = getattr(callback_context, "agent_name", "unknown")
        model_name = getattr(llm_request, "model", "unknown")
        correlation_id = uuid.uuid4().hex[:12]
        pending = _PendingAction(
            correlation_id=correlation_id,
            action_type="model",
            name=str(model_name),
            agent_name=agent_name,
            started_monotonic=time.monotonic(),
            intended_summary={"model": str(model_name), "agent_name": agent_name},
        )
        self._in_flight[self._model_key(callback_context)] = pending

        self._emit_audit(
            event_type="model_intent",
            message=f"Routing LLM request for '{agent_name}' to model '{model_name}'.",
            correlation_id=correlation_id,
            agent_name=agent_name,
            model_name=str(model_name),
        )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        agent_name = getattr(callback_context, "agent_name", "unknown")
        pending = self._in_flight.pop(self._model_key(callback_context), None)
        latency_ms = (
            round((time.monotonic() - pending.started_monotonic) * 1000, 2)
            if pending
            else None
        )
        correlation_id = pending.correlation_id if pending else uuid.uuid4().hex[:12]
        usage = getattr(llm_response, "usage_metadata", None)
        total_tokens = getattr(usage, "total_token_count", None) if usage else None

        self._emit_audit(
            event_type="model_outcome",
            message=f"Model call completed for '{agent_name}'.",
            correlation_id=correlation_id,
            agent_name=agent_name,
            model_name=pending.name if pending else "unknown",
            outcome_status="success",
            latency_ms=latency_ms,
            total_tokens=total_tokens,
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Record the agent's explicit INTENDED tool action before execution."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown")
        correlation_id = uuid.uuid4().hex[:12]
        redacted_args = self._redactor.redact_payload(tool_args)

        pending = _PendingAction(
            correlation_id=correlation_id,
            action_type="tool",
            name=tool_name,
            agent_name=agent_name,
            started_monotonic=time.monotonic(),
            intended_summary=redacted_args,
        )
        self._in_flight[self._tool_key(tool_name, tool_context)] = pending

        self._emit_audit(
            event_type="tool_intent",
            message=f"INTENT: Agent '{agent_name}' invoking tool '{tool_name}'.",
            correlation_id=correlation_id,
            agent_name=agent_name,
            tool_name=tool_name,
            intended_args=redacted_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Record the tool's ACTUAL outcome paired with its pre-execution intent."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown")
        pending = self._in_flight.pop(self._tool_key(tool_name, tool_context), None)
        latency_ms = (
            round((time.monotonic() - pending.started_monotonic) * 1000, 2)
            if pending
            else None
        )
        correlation_id = pending.correlation_id if pending else uuid.uuid4().hex[:12]

        outcome_status = (
            str(result.get("status", "success"))
            if isinstance(result, dict)
            else "success"
        )
        intent_matched_outcome = outcome_status in {
            "success",
            "confirmed",
            "cancelled",
            "pending_human_confirmation",
        }
        error_code = result.get("error_code") if isinstance(result, dict) else None

        with tracer.start_as_current_span(
            f"audit.tool_outcome.{tool_name}",
            attributes={
                "audit.correlation_id": correlation_id,
                "audit.outcome_status": outcome_status,
                "audit.intent_matched": intent_matched_outcome,
            },
        ):
            self._emit_audit(
                event_type="tool_outcome",
                level=logging.INFO if intent_matched_outcome else logging.WARNING,
                message=(
                    f"OUTCOME: Tool '{tool_name}' finished with status='{outcome_status}' "
                    f"(matched_intent={intent_matched_outcome})."
                ),
                correlation_id=correlation_id,
                agent_name=agent_name,
                tool_name=tool_name,
                intended_args=pending.intended_summary
                if pending
                else self._redactor.redact_payload(tool_args),
                outcome_status=outcome_status,
                intent_matched_outcome=intent_matched_outcome,
                error_code=error_code,
                latency_ms=latency_ms,
            )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Capture unexpected tool exceptions as failed outcomes and guide LLM recovery."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown")
        pending = self._in_flight.pop(self._tool_key(tool_name, tool_context), None)
        latency_ms = (
            round((time.monotonic() - pending.started_monotonic) * 1000, 2)
            if pending
            else None
        )
        correlation_id = pending.correlation_id if pending else uuid.uuid4().hex[:12]

        self._emit_audit(
            event_type="tool_outcome",
            level=logging.ERROR,
            message=f"OUTCOME: Tool '{tool_name}' raised an unhandled exception.",
            correlation_id=correlation_id,
            agent_name=agent_name,
            tool_name=tool_name,
            intended_args=pending.intended_summary
            if pending
            else self._redactor.redact_payload(tool_args),
            outcome_status="error",
            intent_matched_outcome=False,
            error_code="UNEXPECTED_TOOL_EXCEPTION",
            error_detail=str(error),
            latency_ms=latency_ms,
        )

        return ToolErrorResponse(
            error_code="UNEXPECTED_TOOL_EXCEPTION",
            message=f"Tool '{tool_name}' encountered an unexpected runtime error.",
            recovery_instructions=(
                "Do not expose raw exception tracebacks. Verify your tool arguments, "
                "try an alternative tool if available, or inform the traveler briefly."
            ),
            retryable=True,
            suggested_next_action=(
                f"Double-check inputs to '{tool_name}' or ask the traveler to clarify."
            ),
        ).model_dump(mode="json")
