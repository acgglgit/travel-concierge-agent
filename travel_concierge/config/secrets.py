"""Secure secret resolution backed by Google Cloud Secret Manager.

Enforces zero hardcoded API keys across all tools and model clients. In cloud
deployments, secrets are fetched from Google Cloud Secret Manager and cached in
memory with a short TTL. In local development (``use_secret_manager=False``),
secrets are read exclusively from environment variables.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

from travel_concierge.config.settings import AppSettings, get_settings


class SecretResolutionError(RuntimeError):
    """Raised when a required secret cannot be retrieved securely."""


@dataclass
class _CachedSecret:
    value: str
    expires_at: float

    def __repr__(self) -> str:
        return "_CachedSecret(value='[REDACTED]')"


class SecretManagerProvider:
    """Retrieves runtime secrets from Google Cloud Secret Manager or env vars.

    Attributes:
        settings: Application configuration controlling GCP project and mode.
        cache_ttl_seconds: Duration to keep decrypted secrets in process RAM.
    """

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        cache_ttl_seconds: int = 300,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._cache_ttl_seconds = cache_ttl_seconds
        self._client = client
        self._cache: dict[str, _CachedSecret] = {}

    def _get_gcp_client(self) -> Any:
        """Lazily initialize the Google Cloud Secret Manager client."""
        if self._client is None:
            try:
                from google.cloud import secretmanager
            except ImportError as exc:
                raise SecretResolutionError(
                    "google-cloud-secret-manager is required when USE_SECRET_MANAGER=true."
                ) from exc
            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(
        self,
        secret_name: str,
        *,
        env_var: str | None = None,
        version: str = "latest",
        required: bool = True,
    ) -> str | None:
        """Fetch a secret value securely without logging or hardcoding it.

        Args:
            secret_name: Secret ID in Google Cloud Secret Manager.
            env_var: Local environment variable fallback when Secret Manager is disabled.
            version: Secret Manager version alias or numeric version (default: ``latest``).
            required: If ``True``, raises ``SecretResolutionError`` when missing.

        Returns:
            The resolved secret string, or ``None`` if optional and unavailable.
        """
        cache_key = f"{secret_name}:{version}"
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and cached.expires_at > now:
            return cached.value

        value: str | None = None
        if self._settings.use_secret_manager:
            if not self._settings.gcp_project_id:
                raise SecretResolutionError(
                    "GOOGLE_CLOUD_PROJECT must be set when USE_SECRET_MANAGER=true."
                )
            resource_name = (
                f"projects/{self._settings.gcp_project_id}/secrets/"
                f"{secret_name}/versions/{version}"
            )
            try:
                client = self._get_gcp_client()
                response = client.access_secret_version(request={"name": resource_name})
                value = response.payload.data.decode("utf-8").strip()
            except Exception as exc:  # noqa: BLE001
                raise SecretResolutionError(
                    f"Failed to access secret '{secret_name}' from Secret Manager: {exc}"
                ) from exc
        elif env_var:
            raw = os.getenv(env_var, "").strip()
            value = raw or None

        if not value:
            if required:
                hint = (
                    f"Store secret '{secret_name}' in Secret Manager"
                    if self._settings.use_secret_manager
                    else f"Export environment variable '{env_var}'"
                )
                raise SecretResolutionError(
                    f"Required secret '{secret_name}' is not configured. {hint}."
                )
            return None

        self._cache[cache_key] = _CachedSecret(
            value=value, expires_at=now + self._cache_ttl_seconds
        )
        return value

    def inject_gemini_api_key(self) -> str | None:
        """Resolve and export ``GEMINI_API_KEY`` for ADK when not using Vertex AI.

        When ``GOOGLE_GENAI_USE_VERTEXAI=TRUE``, ADC/Workload Identity is used
        instead of an API key, so this method returns ``None``.
        """
        if self._settings.use_vertex_ai:
            return None
        key = self.get_secret(
            self._settings.gemini_api_key_secret_name,
            env_var="GEMINI_API_KEY",
            required=False,
        )
        if key:
            os.environ["GEMINI_API_KEY"] = key
        return key

    def clear_cache(self) -> None:
        """Evict all cached secret values from memory."""
        self._cache.clear()
