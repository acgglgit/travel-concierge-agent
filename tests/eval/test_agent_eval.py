"""Automated evaluation regression suite (offline golden dataset + live ADK evalset)."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from tests._adk_test_stubs import install_stubs_if_missing

install_stubs_if_missing()

from scripts.run_eval import run_deterministic_golden_suite  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class TestAgentEvaluationSuite(unittest.IsolatedAsyncioTestCase):
    def test_deterministic_golden_dataset_passes_100_percent(self) -> None:
        dataset_path = REPO_ROOT / "evals" / "golden_dataset.json"
        passed, total, failures = run_deterministic_golden_suite(dataset_path)
        self.assertGreater(total, 0)
        self.assertEqual(failures, [], f"Golden eval regressions detected: {failures}")
        self.assertEqual(passed, total)

    def test_adk_evalset_and_test_config_schemas_are_valid(self) -> None:
        evalset = json.loads(
            (REPO_ROOT / "evals" / "travel_concierge.evalset.json").read_text(
                encoding="utf-8"
            )
        )
        config = json.loads(
            (REPO_ROOT / "evals" / "test_config.json").read_text(encoding="utf-8")
        )
        self.assertIn("eval_set_id", evalset)
        self.assertGreaterEqual(len(evalset["eval_cases"]), 4)
        self.assertIn("tool_trajectory_avg_score", config["criteria"])
        self.assertGreaterEqual(config["criteria"]["tool_trajectory_avg_score"], 0.8)

    @unittest.skipUnless(
        os.getenv("RUN_LIVE_EVALS") == "1",
        "Set RUN_LIVE_EVALS=1 with Gemini/Vertex AI credentials to run live AgentEvaluator.",
    )
    async def test_live_adk_agent_evaluator(self) -> None:
        from google.adk.evaluation.agent_evaluator import AgentEvaluator

        await AgentEvaluator.evaluate(
            agent_module="travel_concierge.agent",
            agent_name="root_agent",
            eval_dataset_file_path_or_dir=str(
                REPO_ROOT / "evals" / "travel_concierge.evalset.json"
            ),
        )


if __name__ == "__main__":
    unittest.main()
