"""Token-budget-aware history compaction complementing ADK EventsCompactionConfig.

While ADK's ``EventsCompactionConfig`` and ``ContextCacheConfig`` manage event
summarization and prefix caching inside the ADK ``App``, this module provides a
deterministic sliding-window + extractive summary compactor for custom runners,
diagnostics, and regression testing of context bloat management.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from travel_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor


@dataclass(frozen=True)
class ConversationTurn:
    """Single turn in a conversation history eligible for compaction."""

    role: str
    content: str
    turn_index: int


@dataclass(frozen=True)
class CompactionResult:
    """Summary of a compaction cycle showing token savings and retained turns."""

    compacted_summary: str | None
    retained_turns: list[ConversationTurn]
    compacted_turn_count: int
    tokens_before: int
    tokens_after: int

    @property
    def was_compacted(self) -> bool:
        return self.compacted_turn_count > 0


class SlidingWindowHistoryCompactor:
    """Compacts older conversation turns when estimated tokens exceed a budget."""

    def __init__(
        self,
        *,
        max_history_tokens: int = 6000,
        recent_turns_to_keep: int = 4,
        overlap_turns: int = 1,
        redactor: PIIRedactor | None = None,
    ) -> None:
        if max_history_tokens < 100:
            raise ValueError("max_history_tokens must be at least 100.")
        self._max_history_tokens = max_history_tokens
        self._recent_turns_to_keep = max(1, recent_turns_to_keep)
        self._overlap_turns = max(0, overlap_turns)
        self._redactor = redactor or get_pii_redactor()

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Approximate token count (~4 characters per token for English text)."""
        if not text:
            return 0
        return max(1, math.ceil(len(text) / 4))

    def _estimate_history_tokens(self, turns: list[ConversationTurn]) -> int:
        return sum(self.estimate_tokens(t.content) + 6 for t in turns)

    def _summarize_turns(self, turns: list[ConversationTurn]) -> str:
        """Build a compact, PII-redacted bullet summary of evicted conversation turns."""
        highlights: list[str] = []
        for turn in turns:
            clean = self._redactor.redact_text(" ".join(turn.content.split()))
            snippet = clean if len(clean) <= 140 else f"{clean[:137]}..."
            highlights.append(f"- [turn {turn.turn_index} | {turn.role}]: {snippet}")
        header = f"Compacted conversation summary ({len(turns)} earlier turns):"
        return "\n".join([header, *highlights])

    def compact(self, turns: list[ConversationTurn]) -> CompactionResult:
        """Compact conversation history if total tokens exceed ``max_history_tokens``."""
        tokens_before = self._estimate_history_tokens(turns)
        if tokens_before <= self._max_history_tokens or len(turns) <= self._recent_turns_to_keep:
            return CompactionResult(
                compacted_summary=None,
                retained_turns=list(turns),
                compacted_turn_count=0,
                tokens_before=tokens_before,
                tokens_after=tokens_before,
            )

        split_idx = max(1, len(turns) - self._recent_turns_to_keep)
        summary_end = min(len(turns), split_idx + self._overlap_turns)
        turns_to_summarize = turns[:summary_end]
        retained = list(turns[split_idx:])

        summary = self._summarize_turns(turns_to_summarize)
        tokens_after = self.estimate_tokens(summary) + self._estimate_history_tokens(retained)

        # If still above budget due to exceptionally long summary, truncate summary lines.
        if tokens_after > self._max_history_tokens:
            max_summary_chars = max(
                160, (self._max_history_tokens - self._estimate_history_tokens(retained)) * 4
            )
            summary = f"{summary[:max_summary_chars]}... [truncated to token budget]"
            tokens_after = self.estimate_tokens(summary) + self._estimate_history_tokens(retained)

        return CompactionResult(
            compacted_summary=summary,
            retained_turns=retained,
            compacted_turn_count=split_idx,
            tokens_before=tokens_before,
            tokens_after=tokens_after,
        )
