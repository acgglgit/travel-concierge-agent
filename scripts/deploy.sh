#!/usr/bin/env bash
# Deploy VoyageCraft Travel Concierge via Google ADK CLI (Agent Engine or Cloud Run).
set -euo pipefail

TARGET="${1:-cloud_run}"
PROJECT_ID="${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT before deploying}"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
SERVICE_NAME="${SERVICE_NAME:-voyagecraft-travel-concierge}"
STAGING_BUCKET="${AGENT_STAGING_BUCKET:-gs://${PROJECT_ID}-voyagecraft-staging}"

case "${TARGET}" in
  agent_engine)
    echo "Deploying VoyageCraft to Vertex AI Agent Engine in ${PROJECT_ID} (${REGION})..."
    adk deploy agent_engine \
      --project="${PROJECT_ID}" \
      --region="${REGION}" \
      --staging_bucket="${STAGING_BUCKET}" \
      --display_name="${SERVICE_NAME}" \
      travel_concierge
    ;;
  cloud_run)
    echo "Deploying VoyageCraft to Cloud Run (${SERVICE_NAME}) with ADK Web UI..."
    adk deploy cloud_run \
      --project="${PROJECT_ID}" \
      --region="${REGION}" \
      --service_name="${SERVICE_NAME}" \
      --app_name="voyagecraft_travel_concierge" \
      --with_ui \
      --trace_to_cloud \
      travel_concierge
    ;;
  *)
    echo "Usage: $0 [cloud_run|agent_engine]" >&2
    exit 2
    ;;
esac
