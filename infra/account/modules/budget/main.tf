# The Unity Gateway spend budget: the only cost guardrail, with no Azure-side
# budget behind it. It covers all Unity Gateway spend in the account, which is
# all Coding Agent model traffic. There is no workspace filter, because a
# budget's filter can't be changed after it is created.
#
# The Operator is emailed at $500 a month. At $1000 a month Unity Gateway
# blocks further requests (BLOCK_USAGE, Beta) and emails the Operator. The API
# allows a block only on Unity Gateway budgets, and only on the highest shared
# threshold of a period. Enforcement is approximate: requests already in flight
# finish, so spend can pass $1000 a little before the block takes effect.
#
# The provider takes BLOCK_USAGE and the Unity Gateway resource type, so the
# hard cap is plain Terraform and needs no reconcile script.
resource "databricks_budget" "unity_gateway" {
  display_name  = "unity-gateway-monthly"
  resource_type = "BUDGET_RESOURCE_TYPE_UNITY_AI_GATEWAY"

  # What the API reports for a budget with no filter; declared so a second plan
  # shows no changes.
  filter {}

  alert_configurations {
    time_period        = "MONTH"
    trigger_type       = "CUMULATIVE_SPENDING_EXCEEDED"
    quantity_type      = "LIST_PRICE_DOLLARS_USD"
    quantity_threshold = "500"
    scope_type         = "ALERT_CONFIGURATION_SCOPE_TYPE_SHARED"

    action_configurations {
      action_type = "EMAIL_NOTIFICATION"
      target      = var.operator_email
    }
  }

  alert_configurations {
    time_period        = "MONTH"
    trigger_type       = "CUMULATIVE_SPENDING_EXCEEDED"
    quantity_type      = "LIST_PRICE_DOLLARS_USD"
    quantity_threshold = "1000"
    scope_type         = "ALERT_CONFIGURATION_SCOPE_TYPE_SHARED"

    action_configurations {
      action_type = "BLOCK_USAGE"
    }

    action_configurations {
      action_type = "EMAIL_NOTIFICATION"
      target      = var.operator_email
    }
  }
}
