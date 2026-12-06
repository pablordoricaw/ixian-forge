variable "operator_email" {
  description = "Email address the budget alerts go to: the Operator's."
  type        = string

  validation {
    condition     = can(regex("^[^@[:space:]]+@[^@[:space:]]+$", var.operator_email))
    error_message = "operator_email must be an email address."
  }
}
