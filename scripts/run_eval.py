#!/usr/bin/env python3
"""Automated Golden Dataset Evaluation Harness for VoyageCraft Travel Concierge.

Runs deterministic regression checks across tools, error recovery, guardrails,
PII redaction, and strategic model routing. Pass ``--live`` to additionally
invoke Google ADK's ``adk eval`` CLI against ``evals/travel_concierge.evalset.json``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_dataset(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run_deterministic_golden_suite(dataset_path: Path) -> tuple[int, int, list[str]]:
    """Execute all deterministic golden evaluation assertions."""
    from travel_concierge.config.model_router import ModelRouter
    from travel_concierge.observability.pii_redactor import PIIRedactor
    from travel_concierge.plugins.guardrails_plugin import PolicyAndGuardrailsPlugin
    from travel_concierge.tools.advisory_tools import (
        calculate_trip_budget_breakdown,
        fetch_destination_weather_advisory,
    )
    from travel_concierge.tools.search_tools import (
        search_available_flights,
        search_boutique_hotels,
    )

    tool_registry = {
        "search_available_flights": search_available_flights,
        "search_boutique_hotels": search_boutique_hotels,
        "fetch_destination_weather_advisory": fetch_destination_weather_advisory,
        "calculate_trip_budget_breakdown": calculate_trip_budget_breakdown,
    }
    dataset = _load_dataset(dataset_path)
    redactor = PIIRedactor()
    router = ModelRouter()

    passed = 0
    total = 0
    failures: list[str] = []

    for case in dataset.get("tool_cases", []):
        total += 1
        fn = tool_registry[case["tool"]]
        res = fn(**case["args"])
        ok = res.get("status") == case["expect_status"]
        if ok and "expect_min_matches" in case:
            ok = res.get("total_matches", 0) >= case["expect_min_matches"]
        if ok and "expect_first_id" in case:
            items = res.get("flights") or res.get("hotels") or []
            first = items[0] if items else {}
            found_id = first.get("flight_id") or first.get("hotel_id")
            ok = found_id == case["expect_first_id"]
        if ok and "expect_error_code" in case:
            ok = res.get("error_code") == case["expect_error_code"]
        if ok and "expect_recovery_substring" in case:
            ok = case["expect_recovery_substring"] in res.get("recovery_instructions", "")
        if ok and "expect_season" in case:
            ok = res.get("season_label") == case["expect_season"]
        if ok and "expect_within_budget" in case:
            ok = res.get("within_budget") is case["expect_within_budget"]

        if ok:
            passed += 1
        else:
            failures.append(f"tool_case '{case['case_id']}' failed: got {res}")

    for case in dataset.get("guardrail_cases", []):
        total += 1
        blocked = PolicyAndGuardrailsPlugin.detect_prompt_injection(case["prompt"]) is not None
        if blocked == case["expect_blocked"]:
            passed += 1
        else:
            failures.append(
                f"guardrail_case '{case['case_id']}' failed: expected blocked={case['expect_blocked']}"
            )

    for case in dataset.get("pii_cases", []):
        total += 1
        scrubbed = redactor.redact_text(case["raw_text"])
        leaked = [s for s in case["forbidden_substrings"] if s in scrubbed]
        missing = [m for m in case["required_markers"] if m not in scrubbed]
        if not leaked and not missing:
            passed += 1
        else:
            failures.append(
                f"pii_case '{case['case_id']}' failed: leaked={leaked}, missing={missing}"
            )

    for case in dataset.get("routing_cases", []):
        total += 1
        decision = router.route_for_role(case["role"])
        if decision.tier.value == case["expect_tier"]:
            passed += 1
        else:
            failures.append(
                f"routing_case '{case['case_id']}' failed: got {decision.tier.value}"
            )

    return passed, total, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VoyageCraft automated evaluations.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=REPO_ROOT / "evals" / "golden_dataset.json",
        help="Path to deterministic golden dataset JSON.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Also run live `adk eval` against evals/travel_concierge.evalset.json.",
    )
    args = parser.parse_args()

    passed, total, failures = run_deterministic_golden_suite(args.dataset)
    score_pct = (passed / total * 100.0) if total else 0.0
    print(f"Golden Regression Suite: {passed}/{total} passed ({score_pct:.1f}%)")
    for failure in failures:
        print(f"  FAIL: {failure}")

    if failures:
        return 1

    if args.live:
        cmd = [
            "adk",
            "eval",
            "travel_concierge",
            str(REPO_ROOT / "evals" / "travel_concierge.evalset.json"),
            f"--config_file_path={REPO_ROOT / 'evals' / 'test_config.json'}",
            "--print_detailed_results",
        ]
        print(f"Running live ADK evaluation: {' '.join(cmd)}")
        completed = subprocess.run(cmd, check=False)
        return completed.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
