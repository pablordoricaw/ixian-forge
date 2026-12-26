# The workspace's one SQL warehouse, for the Operator's own queries (such as the
# Unified Tracing spans) and the Unity Gateway usage dashboard. As the only
# warehouse, it is the one the dashboard setup picks.
#
# Serverless needs a Pro warehouse. It is the smallest size, never scales out,
# and stops after 5 idle minutes, so it bills only around actual queries.
resource "databricks_sql_endpoint" "this" {
  name                      = "wh-ixian-forge"
  warehouse_type            = "PRO"
  enable_serverless_compute = true
  cluster_size              = "2X-Small"
  min_num_clusters          = 1
  max_num_clusters          = 1
  auto_stop_mins            = 5
}
