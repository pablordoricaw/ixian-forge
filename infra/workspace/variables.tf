variable "gemini_project_id" {
  description = "The Google Cloud project the gcp root creates, whose Vertex AI serves Gemini. mise's workspace:plan task takes it from gcloud (TF_VAR_gemini_project_id), so it is never committed."
  type        = string
}
