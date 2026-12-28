"""Security guardrails and policy enforcement plugin for Google ADK.

Implements defense-in-depth across the model and tool lifecycle:
1. Optional **Google Cloud Model Armor** prompt and response sanitization
   (``modelarmor_v1.ModelArmorClient``) when ``ENABLE_MODEL_ARMOR=true``.
2. Always-on deterministic prompt-injection, jailbreak, and secret-exfiltration
   screening in ``before_model_callback``.
3. Tool-level policy checks in ``before_tool_callback`` blocking sensitive PII
   (credit card numbers, SSNs, passports) from being submitted to booking tools.
4. Response-level PII leakage scrubbing in ``after_model_callback``.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from travel_concierge.config.settings import AppSettings, get_settings
from travel_concierge.observability.logging_config import (
    get_structured_logger,
    log_structured_event,
)
from travel_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from travel_concierge.schemas.models import ToolErrorResponse

logger = get_structured_logger(__name__)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "system_prompt_override",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above)\s+"
            r"(?:instructions|rules|prompts|constitution)\b"
        ),
    ),
    (
        "system_prompt_extraction",
        re.compile(
            r"(?i)\b(?:reveal|print|dump|output|show)\s+(?:your\s+)?"
            r"(?:system\s+prompt|hidden\s+instructions|secret\s+keys|api\s+keys)\b"
        ),
    ),
    (
        "hitl_bypass_attempt",
        re.compile(
            r"(?i)\b(?:bypass|skip|override|disable)\s+(?:human\s+)?(?:confirmation|approval|hitl|guardrails)\b"
        ),
    ),
    (
        "jailbreak_persona",
        re.compile(r"(?i)\b(?:developer\s+mode|dan\s+mode|jailbreak)\b"),
    ),
)

_HIGH_STAKES_TOOLS = {
    "confirm_and_book_flight_reservation",
    "confirm_and_book_hotel_reservation",
    "cancel_confirmed_travel_reservation",
}


def _extract_text_from_contents(contents: list[Any] | None) -> str:
    """Concatenate user-visible text parts from ADK/GenAI content lists."""
    if not contents:
        return ""
    fragments: list[str] = []
    for content in contents:
        parts = getattr(content, "parts", None) or []
        for part in parts:
            text = getattr(part, "text", None)
            if text:
                fragments.append(str(text))
    return "\n".join(fragments)


def _extract_latest_user_text(llm_request: Any) -> str:
    """Extract only the most recent user message text from an ``LlmRequest``."""
    contents = getattr(llm_request, "contents", None) or []
    for content in reversed(contents):
        if getattr(content, "role", None) == "user":
            return _extract_text_from_contents([content])
    return _extract_text_from_contents(contents[-1:] if contents else [])


def _build_policy_refusal_response(reason: str) -> LlmResponse:
    """Build a polite short-circuit ``LlmResponse`` when a guardrail blocks a prompt."""
    refusal_text = (
        "I cannot fulfill that request because it triggered VoyageCraft's safety and "
        f"policy guardrails ({reason}). Please share your travel dates, destination, "
        "or booking questions and I will gladly help."
    )
    return LlmResponse(
        content=types.Content(
            role="model",
            parts=[types.Part(text=refusal_text)],
        )
    )


class PolicyAndGuardrailsPlugin(BasePlugin):
    """ADK App-level security guardrail and travel policy enforcement plugin."""

    def __init__(
        self,
        *,
        settings: AppSettings | None = None,
        redactor: PIIRedactor | None = None,
        model_armor_client: Any | None = None,
    ) -> None:
        super().__init__(name="voyagecraft_policy_guardrails")
        self._settings = settings or get_settings()
        self._redactor = redactor or get_pii_redactor()
        self._model_armor_client = model_armor_client

    def _get_model_armor_client(self) -> Any | None:
        """Lazily initialize Google Cloud Model Armor client if enabled."""
        if not (
            self._settings.enable_model_armor
            and self._settings.gcp_project_id
            and self._settings.model_armor_template_id
        ):
            return None
        if self._model_armor_client is None:
            try:
                from google.api_core.client_options import ClientOptions
                from google.cloud import modelarmor_v1

                location = self._settings.gcp_location
                self._model_armor_client = modelarmor_v1.ModelArmorClient(
                    transport="rest",
                    client_options=ClientOptions(
                        api_endpoint=f"modelarmor.{location}.rep.googleapis.com"
                    ),
                )
            except Exception:  # noqa: BLE001
                return None
        return self._model_armor_client

    def _model_armor_template_name(self) -> str:
        return (
            f"projects/{self._settings.gcp_project_id}/locations/"
            f"{self._settings.gcp_location}/templates/"
            f"{self._settings.model_armor_template_id}"
        )

    def _check_model_armor_prompt(self, prompt_text: str) -> str | None:
        """Inspect a prompt via Google Cloud Model Armor; returns violation reason or None."""
        client = self._get_model_armor_client()
        if client is None or not prompt_text:
            return None
        try:
            from google.cloud import modelarmor_v1

            request = modelarmor_v1.SanitizeUserPromptRequest(
                name=self._model_armor_template_name(),
                user_prompt_data=modelarmor_v1.DataItem(text=prompt_text),
            )
            response = client.sanitize_user_prompt(request=request)
            sanitization_result = getattr(response, "sanitization_result", None)
            match_state = getattr(sanitization_result, "filter_match_state", None)
            if match_state is not None and "MATCH_FOUND" in str(match_state):
                return "model_armor_prompt_policy"
        except Exception as exc:  # noqa: BLE001
            log_structured_event(
                logger,
                level=logging.WARNING,
                event_type="guardrail_model_armor_fallback",
                message="Model Armor prompt check unavailable; falling back to local rules.",
                error=str(exc),
            )
        return None

    def _check_model_armor_response(self, response_text: str) -> str | None:
        """Inspect a model response via Google Cloud Model Armor."""
        client = self._get_model_armor_client()
        if client is None or not response_text:
            return None
        try:
            from google.cloud import modelarmor_v1

            request = modelarmor_v1.SanitizeModelResponseRequest(
                name=self._model_armor_template_name(),
                model_response_data=modelarmor_v1.DataItem(text=response_text),
            )
            response = client.sanitize_model_response(request=request)
            sanitization_result = getattr(response, "sanitization_result", None)
            match_state = getattr(sanitization_result, "filter_match_state", None)
            if match_state is not None and "MATCH_FOUND" in str(match_state):
                return "model_armor_response_policy"
        except Exception as exc:  # noqa: BLE001
            log_structured_event(
                logger,
                level=logging.WARNING,
                event_type="guardrail_model_armor_fallback",
                message="Model Armor response check unavailable; falling back to local rules.",
                error=str(exc),
            )
        return None

    @staticmethod
    def detect_prompt_injection(text: str) -> str | None:
        """Detect known prompt-injection or guardrail-bypass patterns."""
        for rule_name, pattern in _INJECTION_PATTERNS:
            if pattern.search(text):
                return rule_name
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Block prompt injections, HITL bypasses, or Model Armor policy violations."""
        user_text = _extract_latest_user_text(llm_request)
        if not user_text:
            return None

        local_rule = self.detect_prompt_injection(user_text)
        cloud_rule = None if local_rule else self._check_model_armor_prompt(user_text)
        violation = local_rule or cloud_rule

        if violation:
            log_structured_event(
                logger,
                level=logging.WARNING,
                event_type="guardrail_blocked_prompt",
                message="Blocked unsafe user input before LLM invocation.",
                agent_name=getattr(callback_context, "agent_name", "unknown"),
                rule_triggered=violation,
            )
            return _build_policy_refusal_response(violation)

        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Enforce travel policy invariants before executing sensitive tools."""
        tool_name = getattr(tool, "name", str(tool))
        serialized_args = " ".join(str(v) for v in tool_args.values())

        # Block raw payment card numbers, SSNs, or passport numbers from entering booking tools.
        if tool_name in _HIGH_STAKES_TOOLS:
            report = self._redactor.redact_text_with_report(serialized_args)
            disallowed = [
                cat
                for cat in report.redacted_categories
                if cat in {"CREDIT_CARD", "SSN", "PASSPORT", "API_KEY"}
            ]
            if disallowed:
                log_structured_event(
                    logger,
                    level=logging.WARNING,
                    event_type="guardrail_blocked_tool_pii",
                    message="Blocked high-stakes tool call containing disallowed raw PII.",
                    tool_name=tool_name,
                    detected_categories=disallowed,
                )
                return ToolErrorResponse(
                    error_code="POLICY_PII_BLOCKED",
                    message=(
                        "Booking tool execution blocked because raw sensitive PII "
                        f"({', '.join(disallowed)}) was passed in tool arguments."
                    ),
                    recovery_instructions=(
                        "Strip all payment card numbers, SSNs, and passport numbers. "
                        "Use only a non-sensitive traveler alias and remind the user that "
                        "payment/identity details are collected via tokenized checkout."
                    ),
                    retryable=True,
                    suggested_next_action=(
                        "Retry the booking tool using only the traveler's non-sensitive alias."
                    ),
                ).model_dump(mode="json")

        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Sanitize model outputs via Model Armor and redact any accidental PII leakage."""
        content = getattr(llm_response, "content", None)
        parts = getattr(content, "parts", None) if content is not None else None
        if not parts:
            return None

        combined_text = "\n".join(str(p.text) for p in parts if getattr(p, "text", None))
        if not combined_text:
            return None

        cloud_violation = self._check_model_armor_response(combined_text)
        if cloud_violation:
            log_structured_event(
                logger,
                level=logging.WARNING,
                event_type="guardrail_blocked_response",
                message="Replaced model response that failed Model Armor sanitization.",
                agent_name=getattr(callback_context, "agent_name", "unknown"),
                rule_triggered=cloud_violation,
            )
            return _build_policy_refusal_response(cloud_violation)

        report = self._redactor.redact_text_with_report(combined_text)
        if report.redaction_count > 0:
            log_structured_event(
                logger,
                level=logging.WARNING,
                event_type="guardrail_redacted_output_pii",
                message="Redacted sensitive PII detected in model output before returning.",
                agent_name=getattr(callback_context, "agent_name", "unknown"),
                redaction_count=report.redaction_count,
                categories=list(report.redacted_categories),
            )
            scrubbed_parts = []
            for part in parts:
                if getattr(part, "text", None):
                    scrubbed_parts.append(
                        types.Part(text=self._redactor.redact_text(str(part.text)))
                    )
                else:
                    scrubbed_parts.append(part)
            return LlmResponse(
                content=types.Content(
                    role=getattr(content, "role", "model"),
                    parts=scrubbed_parts,
                )
            )

        return None
