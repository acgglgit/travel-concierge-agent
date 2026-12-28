# Secret Manager shells only — NEVER store plaintext secret values in Terraform state.
# Populate versions out-of-band via:
#   gcloud secrets versions add voyagecraft-gemini-api-key --data-file=-

resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = "voyagecraft-gemini-api-key"

  labels = {
    app         = "voyagecraft"
    environment = var.environment
  }

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret" "travel_partner_key" {
  secret_id = "voyagecraft-travel-partner-key"

  labels = {
    app         = "voyagecraft"
    environment = var.environment
  }

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret_iam_member" "gemini_key_accessor" {
  secret_id = google_secret_manager_secret.gemini_api_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_secret_manager_secret_iam_member" "travel_partner_key_accessor" {
  secret_id = google_secret_manager_secret.travel_partner_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}
