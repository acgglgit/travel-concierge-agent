output "service_account_email" {
  description = "Least-privilege runtime service account email."
  value       = google_service_account.agent_runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry Docker repository URL."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent_images.repository_id}"
}

output "staging_bucket_uri" {
  description = "GCS staging bucket URI for `adk deploy agent_engine`."
  value       = "gs://${google_storage_bucket.agent_staging.name}"
}

output "cloud_run_service_uri" {
  description = "Deployed Cloud Run service URL."
  value       = google_cloud_run_v2_service.voyagecraft_agent.uri
}

output "gemini_secret_resource_name" {
  description = "Secret Manager resource name for the Gemini API key shell."
  value       = google_secret_manager_secret.gemini_api_key.name
}
