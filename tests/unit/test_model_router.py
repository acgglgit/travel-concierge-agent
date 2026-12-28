"""Unit tests for strategic model routing and multi-agent ADK topology wiring."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from tests._adk_test_stubs import install_stubs_if_missing

install_stubs_if_missing()

from travel_concierge.agent import CriticApprovalGateAgent, app, root_agent  # noqa: E402
from travel_concierge.config.model_router import ModelRouter, ModelTier  # noqa: E402
from travel_concierge.config.settings import AppSettings  # noqa: E402


class TestModelRouterAndTopology(unittest.IsolatedAsyncioTestCase):
    def test_strategic_model_routing_separates_fast_and_pro_tiers(self) -> None:
        cfg = AppSettings(
            model_fast="gemini-2.5-flash",
            model_reasoning="gemini-2.5-pro",
            model_critic="gemini-2.5-pro",
        )
        router = ModelRouter(cfg)

        self.assertEqual(router.route_for_role("coordinator").tier, ModelTier.FAST)
        self.assertEqual(router.route_for_role("flight_research").model_name, "gemini-2.5-flash")
        self.assertEqual(router.route_for_role("itinerary_architect").tier, ModelTier.REASONING)
        self.assertEqual(
            router.route_for_role("itinerary_architect").model_name, "gemini-2.5-pro"
        )
        self.assertEqual(router.route_for_role("itinerary_critic").tier, ModelTier.CRITIC)

        escalated = router.select_model_for_task(
            task_name="multi_city_plan", constraint_count=5
        )
        self.assertEqual(escalated.tier, ModelTier.REASONING)

    def test_multi_agent_topology_and_app_configuration(self) -> None:
        self.assertEqual(root_agent.name, "voyagecraft_coordinator")
        sub_names = [a.name for a in root_agent.sub_agents]
        self.assertIn("trip_planning_pipeline", sub_names)
        self.assertIn("booking_concierge_agent", sub_names)

        # Verify App-level compaction, context caching, resumability, and plugins
        self.assertIsNotNone(app.events_compaction_config)
        self.assertIsNotNone(app.context_cache_config)
        self.assertTrue(app.resumability_config.is_resumable)
        plugin_names = [p.name for p in app.plugins]
        self.assertIn("voyagecraft_policy_guardrails", plugin_names)
        self.assertIn("voyagecraft_observability_audit", plugin_names)
        self.assertIn("voyagecraft_async_memory", plugin_names)

    async def test_critic_approval_gate_escalates_only_when_approved(self) -> None:
        gate = CriticApprovalGateAgent(name="critic_approval_gate")

        ctx_reject = SimpleNamespace(
            session=SimpleNamespace(state={"critic_evaluation": {"approved": False}})
        )
        events_reject = [ev async for ev in gate._run_async_impl(ctx_reject)]  # type: ignore[arg-type]
        self.assertEqual(len(events_reject), 1)
        self.assertFalse(events_reject[0].actions.escalate)

        ctx_approve = SimpleNamespace(
            session=SimpleNamespace(state={"critic_evaluation": {"approved": True}})
        )
        events_approve = [ev async for ev in gate._run_async_impl(ctx_approve)]  # type: ignore[arg-type]
        self.assertEqual(len(events_approve), 1)
        self.assertTrue(events_approve[0].actions.escalate)


if __name__ == "__main__":
    unittest.main()
