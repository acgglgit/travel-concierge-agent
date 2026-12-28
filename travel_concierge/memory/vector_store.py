"""Persistent SQLite-backed semantic vector store for traveler preferences.

Provides cross-session persistence and cosine-similarity semantic retrieval.
Every stored preference note is actively scrubbed through ``PIIRedactor``
before embedding and database insertion so sensitive personal data is never
persisted to disk.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from travel_concierge.config.settings import AppSettings, get_settings
from travel_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_EMBEDDING_DIM = 96


def _compute_normalized_embedding(text: str, dim: int = _EMBEDDING_DIM) -> list[float]:
    """Compute a deterministic L2-normalized bag-of-ngrams embedding vector.

    This local embedding generator enables zero-dependency offline semantic
    similarity search during development and automated CI evaluation while
    preserving the exact cosine-similarity interface used with Vertex AI
    embeddings in cloud deployments.
    """
    vector = [0.0] * dim
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vector

    features: list[str] = list(tokens)
    for token in tokens:
        if len(token) >= 4:
            for idx in range(len(token) - 2):
                features.append(f"tri:{token[idx : idx + 3]}")
    for idx in range(len(tokens) - 1):
        features.append(f"bi:{tokens[idx]}_{tokens[idx + 1]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
        bucket = int.from_bytes(digest, "big") % dim
        vector[bucket] += 1.0

    norm = math.sqrt(sum(v * v for v in vector))
    if norm > 0.0:
        vector = [v / norm for v in vector]
    return vector


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length normalized vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    return sum(a * b for a, b in zip(vec_a, vec_b, strict=True))


@dataclass(frozen=True)
class PreferenceRecord:
    """Single persistently stored traveler preference entry."""

    record_id: int
    traveler_id: str
    category: str
    note: str
    created_at: str
    similarity_score: float = 1.0


class PersistentPreferenceVectorStore:
    """SQLite-persisted semantic vector store with mandatory PII redaction."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        settings: AppSettings | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        cfg = settings or get_settings()
        raw_path = db_path if db_path is not None else cfg.preference_store_db_path
        self._db_path = str(raw_path)
        self._redactor = redactor or get_pii_redactor()
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS traveler_preferences (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    traveler_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    note TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(traveler_id, category, note)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_traveler_prefs_traveler
                ON traveler_preferences (traveler_id)
                """
            )

    def upsert_preference(
        self,
        *,
        traveler_id: str,
        category: str,
        note: str,
    ) -> PreferenceRecord:
        """Scrub PII, embed, and persist a traveler preference note idempotently."""
        scrubbed_note = self._redactor.redact_text(note.strip())
        scrubbed_category = category.strip().lower()
        embedding = _compute_normalized_embedding(f"{scrubbed_category} {scrubbed_note}")
        created_at = datetime.now(tz=UTC).isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO traveler_preferences (
                    traveler_id, category, note, embedding_json, created_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(traveler_id, category, note)
                DO UPDATE SET created_at = excluded.created_at
                """,
                (
                    traveler_id.strip(),
                    scrubbed_category,
                    scrubbed_note,
                    json.dumps(embedding),
                    created_at,
                ),
            )
            row = conn.execute(
                """
                SELECT id, traveler_id, category, note, created_at
                FROM traveler_preferences
                WHERE traveler_id = ? AND category = ? AND note = ?
                """,
                (traveler_id.strip(), scrubbed_category, scrubbed_note),
            ).fetchone()

        return PreferenceRecord(
            record_id=int(row["id"]),
            traveler_id=str(row["traveler_id"]),
            category=str(row["category"]),
            note=str(row["note"]),
            created_at=str(row["created_at"]),
            similarity_score=1.0,
        )

    def search_preferences(
        self,
        *,
        traveler_id: str,
        query: str,
        top_k: int = 5,
    ) -> list[PreferenceRecord]:
        """Semantically rank and return the most relevant stored traveler preferences."""
        query_vec = _compute_normalized_embedding(query)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, traveler_id, category, note, embedding_json, created_at
                FROM traveler_preferences
                WHERE traveler_id = ?
                ORDER BY created_at DESC
                """,
                (traveler_id.strip(),),
            ).fetchall()

        scored: list[PreferenceRecord] = []
        for row in rows:
            stored_vec = json.loads(row["embedding_json"])
            score = _cosine_similarity(query_vec, stored_vec)
            scored.append(
                PreferenceRecord(
                    record_id=int(row["id"]),
                    traveler_id=str(row["traveler_id"]),
                    category=str(row["category"]),
                    note=str(row["note"]),
                    created_at=str(row["created_at"]),
                    similarity_score=round(score, 4),
                )
            )

        scored.sort(key=lambda item: (item.similarity_score, item.created_at), reverse=True)
        return scored[:top_k]

    def list_all(self, traveler_id: str) -> list[PreferenceRecord]:
        """Return all stored preference notes for a traveler in newest-first order."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, traveler_id, category, note, created_at
                FROM traveler_preferences
                WHERE traveler_id = ?
                ORDER BY created_at DESC
                """,
                (traveler_id.strip(),),
            ).fetchall()
        return [
            PreferenceRecord(
                record_id=int(row["id"]),
                traveler_id=str(row["traveler_id"]),
                category=str(row["category"]),
                note=str(row["note"]),
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]


_DEFAULT_STORE: PersistentPreferenceVectorStore | None = None


def get_preference_store() -> PersistentPreferenceVectorStore:
    """Return the shared persistent preference vector store."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = PersistentPreferenceVectorStore()
    return _DEFAULT_STORE
