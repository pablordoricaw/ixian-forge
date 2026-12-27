"""Every grant of the cloud_agents module is in its `grants` output.

infra/workspace/tests/cloud_agents.tftest.hcl compares that output with the
full list of what sp-cloud-agents may hold. Terraform can't list a module's
resources, so a grant left out of outputs.tf would pass there unnoticed.
"""

import re
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parent.parent / "infra" / "workspace" / "modules" / "cloud_agents"


def listed_grants(outputs):
    """The grants that the value of `output "grants"` names. No other output, comment or text counts."""
    block = re.search(r'^output "grants" \{\n(.*?)^\}', outputs, re.MULTILINE | re.DOTALL)
    code = re.sub(r'"[^"\n]*"|(#|//)[^\n]*', "", block[1]) if block else ""
    return set(re.findall(r"\b(databricks_grants?)\.([\w-]+)", code))


class CloudAgentsGrantsTest(unittest.TestCase):
    def test_every_grant_is_in_the_output_the_terraform_tests_check(self):
        code = "\n".join(path.read_text() for path in MODULE.glob("*.tf"))
        declared = re.findall(r'^\s*resource\s+"(databricks_grants?)"\s+"([\w-]+)"', code, re.MULTILINE)
        self.assertTrue(declared)
        self.assertEqual(set(declared), listed_grants((MODULE / "outputs.tf").read_text()))

    def test_a_grant_named_anywhere_else_does_not_count(self):
        outputs = """output "before" {
  value = databricks_grant.before.id
}

output "grants" {
  description = "Not databricks_grant.described."
  value = [
    # databricks_grant.commented
    for grant in [databricks_grant.listed] : {
      principal = grant.principal
    }
  ]
}

output "after" {
  value = databricks_grant.after.id
}
"""
        self.assertEqual(listed_grants(outputs), {("databricks_grant", "listed")})
        self.assertEqual(listed_grants(outputs.replace('"grants"', '"others"')), set())


if __name__ == "__main__":
    unittest.main()
