"""Strategic Model Routing for cost-latency-quality optimization.

Routes lightweight tool orchestration, search, and classification tasks to
Gemini Flash while reserving Gemini Pro for multi-constraint itinerary
planning and self-evaluation critique.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from travel_concierge.config.settings import AppSettings, get_settings


class ModelTier(StrEnum):
    """Logical model capability tiers for agent routing."""

    FAST = "fast"
    REASONING = "reasoning"
    CRITIC = "critic"


@dataclass(frozen=True)
class RoutingDecision:
    """Auditable record describing why a specific model was selected."""

    agent_role: str
    tier: ModelTier
    model_name: str
    rationale: str


class ModelRouter:
    """Maps agent roles and dynamic task characteristics to optimal Gemini models."""

    ROLE_TIER_MAP: dict[str, tuple[ModelTier, str]] = {
        "coordinator": (
            ModelTier.FAST,
            "Low-latency intent routing, delegation, and concise user interaction.",
        ),
        "flight_research": (
            ModelTier.FAST,
            "Deterministic structured flight search and filtering.",
        ),
        "hotel_research": (
            ModelTier.FAST,
            "Deterministic structured hotel lookup and amenity matching.",
        ),
        "destination_advisory": (
            ModelTier.FAST,
            "Rapid seasonal weather and packing advisory retrieval.",
        ),
        "booking_concierge": (
            ModelTier.FAST,
            "Strict schema validation and HITL confirmation orchestration.",
        ),
        "history_compaction": (
            ModelTier.FAST,
            "High-throughput summarization of older conversation turns.",
        ),
        "itinerary_architect": (
            ModelTier.REASONING,
            "Complex multi-constraint planning across budget, timing, weather, and preferences.",
        ),
        "itinerary_critic": (
            ModelTier.CRITIC,
            "High-precision policy, grounding, and quality self-evaluation.",
        ),
    }

    def __init__(self, settings: AppSettings | None = None) -> None:
        self._settings = settings or get_settings()

    def _model_for_tier(self, tier: ModelTier) -> str:
        if tier == ModelTier.FAST:
            return self._settings.model_fast
        if tier == ModelTier.REASONING:
            return self._settings.model_reasoning
        return self._settings.model_critic

    def route_for_role(self, agent_role: str) -> RoutingDecision:
        """Return the strategic model assignment for a named specialist agent."""
        tier, rationale = self.ROLE_TIER_MAP.get(
            agent_role,
            (ModelTier.FAST, "Default fast tier for uncategorized lightweight tasks."),
        )
        return RoutingDecision(
            agent_role=agent_role,
            tier=tier,
            model_name=self._model_for_tier(tier),
            rationale=rationale,
        )

    def select_model_for_task(
        self,
        *,
        task_name: str,
        requires_multi_step_reasoning: bool = False,
        requires_policy_audit: bool = False,
        constraint_count: int = 1,
        estimated_input_tokens: int = 0,
    ) -> RoutingDecision:
        """Dynamically select a model tier based on runtime task complexity.

        Args:
            task_name: Identifier describing the task being routed.
            requires_multi_step_reasoning: Whether deep cross-constraint synthesis is required.
            requires_policy_audit: Whether the task performs self-evaluation or safety review.
            constraint_count: Number of simultaneous user constraints (dates, budget, kids, etc.).
            estimated_input_tokens: Estimated prompt token footprint.

        Returns:
            ``RoutingDecision`` naming the selected tier, model ID, and rationale.
        """
        if requires_policy_audit:
            return RoutingDecision(
                agent_role=task_name,
                tier=ModelTier.CRITIC,
                model_name=self._model_for_tier(ModelTier.CRITIC),
                rationale="Escalated to critic tier for policy and grounding evaluation.",
            )
        if (
            requires_multi_step_reasoning
            or constraint_count >= 4
            or estimated_input_tokens >= 12000
        ):
            return RoutingDecision(
                agent_role=task_name,
                tier=ModelTier.REASONING,
                model_name=self._model_for_tier(ModelTier.REASONING),
                rationale=(
                    "Escalated to reasoning tier due to multi-step synthesis, "
                    f"constraint_count={constraint_count}, tokens={estimated_input_tokens}."
                ),
            )
        return RoutingDecision(
            agent_role=task_name,
            tier=ModelTier.FAST,
            model_name=self._model_for_tier(ModelTier.FAST),
            rationale="Routed to fast tier for low-latency structured execution.",
        )
