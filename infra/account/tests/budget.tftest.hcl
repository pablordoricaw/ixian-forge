# Plan-time checks of the Unity Gateway budget module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# Databricks account.

mock_provider "databricks" {}

variables {
  operator_email = "operator@example.com"
}

run "the_budget_tracks_unity_gateway_spend" {
  command = plan

  module {
    source = "./modules/budget"
  }

  assert {
    condition     = databricks_budget.unity_gateway.resource_type == "BUDGET_RESOURCE_TYPE_UNITY_AI_GATEWAY"
    error_message = "The budget must track Unity Gateway spend, the only resource type that can block usage."
  }
}

run "the_operator_is_alerted_at_500_a_month" {
  command = plan

  module {
    source = "./modules/budget"
  }

  assert {
    condition = anytrue([
      for alert in databricks_budget.unity_gateway.alert_configurations :
      alert.quantity_threshold == "500"
      && alert.time_period == "MONTH"
      && alert.trigger_type == "CUMULATIVE_SPENDING_EXCEEDED"
      && alert.quantity_type == "LIST_PRICE_DOLLARS_USD"
      && alert.scope_type == "ALERT_CONFIGURATION_SCOPE_TYPE_SHARED"
      && length(alert.action_configurations) == 1
      && alert.action_configurations[0].action_type == "EMAIL_NOTIFICATION"
      && alert.action_configurations[0].target == "operator@example.com"
    ])
    error_message = "The budget must email the Operator when shared Unity Gateway spend passes $500 in a month."
  }
}

run "usage_is_blocked_at_1000_a_month" {
  command = plan

  module {
    source = "./modules/budget"
  }

  assert {
    condition = anytrue([
      for alert in databricks_budget.unity_gateway.alert_configurations :
      alert.quantity_threshold == "1000"
      && alert.time_period == "MONTH"
      && alert.trigger_type == "CUMULATIVE_SPENDING_EXCEEDED"
      && alert.quantity_type == "LIST_PRICE_DOLLARS_USD"
      && alert.scope_type == "ALERT_CONFIGURATION_SCOPE_TYPE_SHARED"
      && anytrue([
        for action in alert.action_configurations :
        action.action_type == "BLOCK_USAGE" && action.target == null
      ])
    ])
    error_message = "The budget must block Unity Gateway usage once shared spend reaches $1000 in a month."
  }

  # The API takes BLOCK_USAGE on at most one shared alert per period, and only
  # on the one with the highest threshold.
  assert {
    condition = length([
      for alert in databricks_budget.unity_gateway.alert_configurations : alert
      if anytrue([for action in alert.action_configurations : action.action_type == "BLOCK_USAGE"])
    ]) == 1
    error_message = "Only one alert may block usage."
  }

  assert {
    condition = alltrue([
      for alert in databricks_budget.unity_gateway.alert_configurations :
      tonumber(alert.quantity_threshold) < 1000
      if alert.quantity_threshold != "1000"
    ])
    error_message = "The $1000 hard cap must be the budget's highest threshold."
  }

  assert {
    condition = anytrue([
      for alert in databricks_budget.unity_gateway.alert_configurations :
      alert.quantity_threshold == "1000" && anytrue([
        for action in alert.action_configurations :
        action.action_type == "EMAIL_NOTIFICATION" && action.target == "operator@example.com"
      ])
    ])
    error_message = "The Operator must be emailed when the hard cap blocks usage."
  }
}

run "an_operator_email_that_is_not_an_address_fails_the_plan" {
  command = plan

  module {
    source = "./modules/budget"
  }

  variables {
    operator_email = "not-an-email"
  }

  expect_failures = [var.operator_email]
}

# The API reports an empty filter for a budget created without one; declaring it
# keeps a second plan clean.
run "the_budget_declares_the_empty_filter_the_api_reports" {
  command = plan

  module {
    source = "./modules/budget"
  }

  assert {
    condition     = length(databricks_budget.unity_gateway.filter) == 1
    error_message = "The budget must declare the empty filter the API reports, or every plan shows drift."
  }

  assert {
    condition     = length(databricks_budget.unity_gateway.filter[0].tags) == 0 && length(databricks_budget.unity_gateway.filter[0].workspace_id) == 0
    error_message = "The filter must stay empty: the budget covers all Unity Gateway spend in the account."
  }
}
