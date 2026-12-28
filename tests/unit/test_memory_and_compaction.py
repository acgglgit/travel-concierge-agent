"""Unit tests for persistent vector memory, sliding-window compaction, and async consolidation."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from travel_concierge.memory.async_memory_manager import AsyncMemoryConsolidationManager
from travel_concierge.memory.compaction import (
    ConversationTurn,
    SlidingWindowHistoryCompactor,
)
from travel_concierge.memory.vector_store import PersistentPreferenceVectorStore


class TestMemoryAndCompaction(unittest.IsolatedAsyncioTestCase):
    def test_persistent_vector_store_persists_across_restarts_and_redacts_pii(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "prefs.db"
            store_a = PersistentPreferenceVectorStore(db_path=db_path)
            store_a.upsert_preference(
                traveler_id="traveler_alex",
                category="dietary",
                note="Strictly vegan breakfast; email receipts to alex@example.test",
            )
            store_a.upsert_preference(
                traveler_id="traveler_alex",
                category="seating",
                note="Always prefers an aisle seat on long-haul flights",
            )

            # Re-open a brand new store instance pointing to the same SQLite file
            store_b = PersistentPreferenceVectorStore(db_path=db_path)
            results = store_b.search_preferences(
                traveler_id="traveler_alex",
                query="vegan dining and breakfast options",
                top_k=2,
            )
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0].category, "dietary")
            self.assertNotIn("alex@example.test", results[0].note)
            self.assertIn("[REDACTED_EMAIL]", results[0].note)

    def test_sliding_window_history_compactor_reduces_token_bloat(self) -> None:
        compactor = SlidingWindowHistoryCompactor(
            max_history_tokens=220, recent_turns_to_keep=2, overlap_turns=1
        )
        turns = [
            ConversationTurn(
                role="user" if idx % 2 == 0 else "model",
                content=(
                    f"Turn {idx}: Planning a synthetic multi-city itinerary across Tokyo, "
                    "Barcelona, and Rome with detailed hotel amenities and dining notes. "
                    "Contact alex@example.test if needed."
                ),
                turn_index=idx,
            )
            for idx in range(10)
        ]

        result = compactor.compact(turns)
        self.assertTrue(result.was_compacted)
        self.assertEqual(len(result.retained_turns), 2)
        self.assertLess(result.tokens_after, result.tokens_before)
        self.assertIsNotNone(result.compacted_summary)
        self.assertNotIn("alex@example.test", result.compacted_summary or "")

    async def test_async_memory_manager_runs_non_blocking_background_consolidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = PersistentPreferenceVectorStore(db_path=Path(tmpdir) / "async_prefs.db")
            mock_memory_service = AsyncMock()
            manager = AsyncMemoryConsolidationManager(preference_store=store)

            task = manager.schedule_session_consolidation(
                session={"id": "sess-1"},
                traveler_id="traveler_sam",
                recent_text=(
                    "I always want an aisle seat and a wheelchair accessible room. "
                    "Please keep a relaxed pace and vegan meals."
                ),
                memory_service=mock_memory_service,
            )
            self.assertIsInstance(task, asyncio.Task)
            await manager.flush()

            self.assertEqual(manager.completed_jobs, 1)
            self.assertEqual(manager.failed_jobs, 0)
            mock_memory_service.add_session_to_memory.assert_awaited_once()
            saved = store.list_all("traveler_sam")
            categories = {r.category for r in saved}
            self.assertTrue({"seating", "dietary", "accessibility", "pace"}.issubset(categories))


if __name__ == "__main__":
    unittest.main()
