variable "project_id" {
  description = "Target Google Cloud project ID (never hardcode in version control)."
  type        = string
}

variable "region" {
  description = "Primary Google Cloud region for Vertex AI, Cloud Run, and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment label (dev, staging, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "service_name" {
  description = "Base name for the VoyageCraft agent service and companion resources."
  type        = string
  default     = "voyagecraft-travel-concierge"
}

variable "container_image" {
  description = "Container image URI built by Cloud Build or GitHub Actions for Cloud Run."
  type        = string
  default     = "us-central1-docker.pkg.dev/your-gcp-project-id/voyagecraft/travel-concierge:latest"
}

variable "max_single_booking_usd" {
  description = "Policy guardrail ceiling for a single synthetic booking transaction."
  type        = number
  default     = 3500
}

variable "enable_model_armor" {
  description = "Enable Google Cloud Model Armor prompt and response sanitization."
  type        = bool
  default     = true
}

variable "enable_cloud_dlp" {
  description = "Enable Google Cloud Sensitive Data Protection (DLP) API redaction."
  type        = bool
  default     = true
}

variable "model_armor_template_id" {
  description = "Model Armor template ID provisioned in the target project and region."
  type        = string
  default     = "voyagecraft-guardrails"
}

variable "vertex_agent_engine_id" {
  description = "Optional existing Vertex AI Agent Engine resource ID for managed sessions/memory."
  type        = string
  default     = ""
}
