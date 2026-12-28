"""VoyageCraft Travel Concierge — Multi-Agent ADK Application Definition.

Architecture Overview:
- **Root Coordinator** (``voyagecraft_coordinator``, Gemini Flash):
  Recalls long-term memory (``PreloadMemoryTool`` + vector preference tools) and
  routes requests between planning and HITL booking specialists.
- **Trip Planning Pipeline** (``SequentialAgent``):
  1. ``parallel_travel_research`` (``ParallelAgent``): Concurrently executes
     ``flight_research_agent``, ``hotel_research_agent``, and
     ``destination_advisory_agent`` (all Gemini Flash).
  2. ``itinerary_synthesis_loop`` (``LoopAgent``, max 2 iterations):
     - ``itinerary_architect_agent`` (Gemini Pro) synthesizes grounded itinerary
       + auditable budget via ``calculate_trip_budget_breakdown``.
     - ``itinerary_quality_critic_agent`` (Gemini Pro) performs structured
       self-evaluation outputting ``ItineraryEvaluationReport``.
     - ``critic_approval_gate`` (deterministic ``BaseAgent``) inspects the critic
       report and yields ``EventActions(escalate=True)`` once approved.
- **Booking Specialist** (``booking_concierge_agent``, Gemini Flash):
  Executes high-stakes booking and cancellation tools guarded by mandatory
  Human-in-the-Loop ``ToolContext.request_confirmation(...)`` checkpoints.
- **App Wrapper** (``app``):
  Configures ``EventsCompactionConfig``, ``ContextCacheConfig``,
  ``ResumabilityConfig(is_resumable=True)``, and global ``BasePlugin`` stack
  (Guardrails, Intent-vs-Outcome Observability, Async Memory Consolidation).
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, ParallelAgent, SequentialAgent
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.agents.invocation_context import InvocationContext
from google.adk.apps.app import App, EventsCompactionConfig, ResumabilityConfig
from google.adk.events import Event, EventActions
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from travel_concierge.config.model_router import ModelRouter
from travel_concierge.config.secrets import SecretManagerProvider
from travel_concierge.config.settings import AppSettings, get_settings
from travel_concierge.observability.logging_config import (
    configure_structured_logging,
    get_structured_logger,
    log_structured_event,
)
from travel_concierge.observability.tracing import configure_tracing
from travel_concierge.plugins.guardrails_plugin import PolicyAndGuardrailsPlugin
from travel_concierge.plugins.memory_plugin import AsyncMemoryPlugin
from travel_concierge.plugins.observability_plugin import ObservabilityAndAuditPlugin
from travel_concierge.prompts.constitution import (
    BOOKING_CONCIERGE_INSTRUCTION,
    COORDINATOR_INSTRUCTION,
    DESTINATION_ADVISORY_INSTRUCTION,
    FLIGHT_RESEARCH_INSTRUCTION,
    HOTEL_RESEARCH_INSTRUCTION,
    ITINERARY_ARCHITECT_INSTRUCTION,
    ITINERARY_CRITIC_INSTRUCTION,
)
from travel_concierge.schemas.models import ItineraryEvaluationReport
from travel_concierge.tools.advisory_tools import (
    calculate_trip_budget_breakdown,
    fetch_destination_weather_advisory,
)
from travel_concierge.tools.booking_tools import (
    cancel_confirmed_travel_reservation,
    confirm_and_book_flight_reservation,
    confirm_and_book_hotel_reservation,
)
from travel_concierge.tools.memory_tools import (
    retrieve_traveler_preference_profile,
    save_traveler_preference_note,
)
from travel_concierge.tools.search_tools import (
    search_available_flights,
    search_boutique_hotels,
)

logger = get_structured_logger(__name__)


class CriticApprovalGateAgent(BaseAgent):
    """Deterministic loop-exit controller inspecting ``critic_evaluation`` in session state."""

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        raw_report = ctx.session.state.get("critic_evaluation")
        approved = False
        if isinstance(raw_report, dict):
            approved = bool(raw_report.get("approved", False))
        elif isinstance(raw_report, ItineraryEvaluationReport):
            approved = raw_report.approved
        elif isinstance(raw_report, str):
            try:
                parsed = json.loads(raw_report)
                approved = bool(parsed.get("approved", False))
            except json.JSONDecodeError:
                approved = False

        log_structured_event(
            logger,
            event_type="critic_approval_gate",
            message=f"Self-evaluation critic gate decision: approved={approved}.",
            approved=approved,
        )
        yield Event(
            author=self.name,
            actions=EventActions(escalate=approved),
        )


def build_agent_topology(
    settings: AppSettings | None = None,
) -> tuple[LlmAgent, App]:
    """Construct the full VoyageCraft multi-agent tree and ADK ``App`` container."""
    cfg = settings or get_settings()
    configure_structured_logging(cfg)
    configure_tracing(cfg)
    SecretManagerProvider(cfg).inject_gemini_api_key()

    router = ModelRouter(cfg)
    fast_coord = router.route_for_role("coordinator")
    fast_flight = router.route_for_role("flight_research")
    fast_hotel = router.route_for_role("hotel_research")
    fast_advisory = router.route_for_role("destination_advisory")
    fast_booking = router.route_for_role("booking_concierge")
    pro_architect = router.route_for_role("itinerary_architect")
    pro_critic = router.route_for_role("itinerary_critic")

    # --- Parallel Research Stage (Fast Tier: Gemini Flash) ---
    flight_research_agent = LlmAgent(
        name="flight_research_agent",
        model=fast_flight.model_name,
        description="Searches synthetic flight schedules and fares for requested routes.",
        instruction=FLIGHT_RESEARCH_INSTRUCTION,
        tools=[search_available_flights],
        output_key="flight_options",
    )

    hotel_research_agent = LlmAgent(
        name="hotel_research_agent",
        model=fast_hotel.model_name,
        description="Searches synthetic boutique hotels matching nightly rate and amenities.",
        instruction=HOTEL_RESEARCH_INSTRUCTION,
        tools=[search_boutique_hotels],
        output_key="hotel_options",
    )

    destination_advisory_agent = LlmAgent(
        name="destination_advisory_agent",
        model=fast_advisory.model_name,
        description="Provides seasonal weather norms and packing guidance.",
        instruction=DESTINATION_ADVISORY_INSTRUCTION,
        tools=[fetch_destination_weather_advisory],
        output_key="weather_advisory",
    )

    parallel_travel_research = ParallelAgent(
        name="parallel_travel_research",
        description="Concurrently gathers flight options, boutique hotels, and weather advisories.",
        sub_agents=[
            flight_research_agent,
            hotel_research_agent,
            destination_advisory_agent,
        ],
    )

    # --- Synthesis + Self-Evaluation Loop (Reasoning & Critic Tiers: Gemini Pro) ---
    itinerary_architect_agent = LlmAgent(
        name="itinerary_architect_agent",
        model=pro_architect.model_name,
        description=(
            "Synthesizes multi-day itineraries and computes auditable budget breakdowns "
            "from parallel research outputs."
        ),
        instruction=ITINERARY_ARCHITECT_INSTRUCTION,
        tools=[calculate_trip_budget_breakdown],
        output_key="draft_itinerary",
    )

    itinerary_quality_critic_agent = LlmAgent(
        name="itinerary_quality_critic_agent",
        model=pro_critic.model_name,
        description=(
            "Self-evaluation guardrail auditing grounding, budget compliance, preference "
            "alignment, and PII safety."
        ),
        instruction=ITINERARY_CRITIC_INSTRUCTION,
        output_schema=ItineraryEvaluationReport,
        output_key="critic_evaluation",
    )

    critic_approval_gate = CriticApprovalGateAgent(
        name="critic_approval_gate",
        description="Exits the itinerary refinement loop once the critic approves.",
    )

    itinerary_synthesis_loop = LoopAgent(
        name="itinerary_synthesis_loop",
        description="Iteratively refines the trip itinerary until the quality critic approves.",
        sub_agents=[
            itinerary_architect_agent,
            itinerary_quality_critic_agent,
            critic_approval_gate,
        ],
        max_iterations=2,
    )

    # --- Sequential Trip Planning Pipeline ---
    trip_planning_pipeline = SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "End-to-end trip planning workflow: parallel flight/hotel/weather research "
            "followed by self-critiqued itinerary architecture."
        ),
        sub_agents=[parallel_travel_research, itinerary_synthesis_loop],
    )

    # --- High-Stakes HITL Booking Specialist (Fast Tier: Gemini Flash) ---
    booking_concierge_agent = LlmAgent(
        name="booking_concierge_agent",
        model=fast_booking.model_name,
        description=(
            "Handles synthetic flight/hotel reservations and cancellations gated by "
            "mandatory Human-in-the-Loop confirmation checkpoints."
        ),
        instruction=BOOKING_CONCIERGE_INSTRUCTION,
        tools=[
            confirm_and_book_flight_reservation,
            confirm_and_book_hotel_reservation,
            cancel_confirmed_travel_reservation,
        ],
    )

    # --- Root Coordinator Agent ---
    coordinator_agent = LlmAgent(
        name="voyagecraft_coordinator",
        model=fast_coord.model_name,
        description=(
            "VoyageCraft Travel Concierge root coordinator managing traveler memory, "
            "trip planning delegation, and HITL booking workflows."
        ),
        instruction=COORDINATOR_INSTRUCTION,
        tools=[
            PreloadMemoryTool(),
            retrieve_traveler_preference_profile,
            save_traveler_preference_note,
        ],
        sub_agents=[trip_planning_pipeline, booking_concierge_agent],
    )

    # --- ADK App Container (Compaction + Context Caching + Resumability + Plugins) ---
    adk_app = App(
        name=cfg.app_name,
        root_agent=coordinator_agent,
        plugins=[
            PolicyAndGuardrailsPlugin(settings=cfg),
            ObservabilityAndAuditPlugin(),
            AsyncMemoryPlugin(root_agent_name=coordinator_agent.name),
        ],
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap_size,
        ),
        context_cache_config=ContextCacheConfig(
            min_tokens=cfg.context_cache_min_tokens,
            ttl_seconds=cfg.context_cache_ttl_seconds,
            cache_intervals=cfg.context_cache_intervals,
        ),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )

    log_structured_event(
        logger,
        event_type="topology_initialized",
        message="Initialized VoyageCraft multi-agent ADK App.",
        app_name=cfg.app_name,
        model_fast=cfg.model_fast,
        model_reasoning=cfg.model_reasoning,
        model_critic=cfg.model_critic,
        compaction_interval=cfg.compaction_interval,
        is_resumable=True,
    )
    return coordinator_agent, adk_app


root_agent, app = build_agent_topology()
