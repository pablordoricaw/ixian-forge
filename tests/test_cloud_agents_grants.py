"""Every grant of the cloud_agents module is in its `grants` output.

infra/workspace/tests/cloud_agents.tftest.hcl compares that output with the
full list of what sp-cloud-agents may hold. Terraform can't list a module's
resources, so a grant left out of outputs.tf would pass there unnoticed.
"""

import re
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parent.parent / "infra" / "workspace" / "modules" / "cloud_agents"


class CloudAgentsGrantsTest(unittest.TestCase):
    def test_every_grant_is_in_the_output_the_terraform_tests_check(self):
        code = "\n".join(path.read_text() for path in MODULE.glob("*.tf"))
        declared = re.findall(r'^\s*resource\s+"(databricks_grants?)"\s+"([\w-]+)"', code, re.MULTILINE)
        output = re.sub(r"(#|//).*", "", (MODULE / "outputs.tf").read_text())
        listed = re.findall(r"\b(databricks_grants?)\.([\w-]+)", output)
        self.assertTrue(declared)
        self.assertEqual(set(declared), set(listed))


if __name__ == "__main__":
    unittest.main()
