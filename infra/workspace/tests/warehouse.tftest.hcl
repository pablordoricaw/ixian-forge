# Plan-time checks of the warehouse module against a mock provider.
# terraform test keeps its own in-memory state, so these never touch the
# workspace.

mock_provider "databricks" {}

run "the_warehouse_is_serverless" {
  command = plan

  module {
    source = "./modules/warehouse"
  }

  # Serverless needs a Pro warehouse. The workspace is serverless-only (ADR-0001).
  assert {
    condition = (
      databricks_sql_endpoint.this.enable_serverless_compute == true &&
      databricks_sql_endpoint.this.warehouse_type == "PRO"
    )
    error_message = "The warehouse must be a serverless Pro warehouse."
  }
}

run "the_warehouse_stays_small_and_stops_itself" {
  command = plan

  module {
    source = "./modules/warehouse"
  }

  assert {
    condition     = databricks_sql_endpoint.this.cluster_size == "2X-Small"
    error_message = "The warehouse must be the smallest size: it only serves the Operator's own queries and the usage dashboard."
  }

  assert {
    condition     = databricks_sql_endpoint.this.min_num_clusters == 1 && databricks_sql_endpoint.this.max_num_clusters == 1
    error_message = "The warehouse must not scale out."
  }

  # 0 means never stop.
  assert {
    condition     = databricks_sql_endpoint.this.auto_stop_mins == 5
    error_message = "The warehouse must stop after 5 idle minutes, so it doesn't bill while nobody queries."
  }
}
