resource "google_service_account" "agent_runtime" {
  account_id   = "${var.service_name}-sa"
  display_name = "VoyageCraft Travel Concierge Runtime Service Account (${var.environment})"
  description  = "Least-privilege identity for VoyageCraft ADK agent runtime."

  depends_on = [google_project_service.enabled_apis]
}

locals {
  agent_runtime_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/modelarmor.user",
    "roles/monitoring.metricWriter",
    "roles/storage.objectUser",
  ])
}

resource "google_project_iam_member" "agent_runtime_bindings" {
  for_each = local.agent_runtime_roles

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.agent_runtime.email}"
}
