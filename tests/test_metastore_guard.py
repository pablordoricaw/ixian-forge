"""The metastore can never be destroyed by Terraform.

The account root imports the metastore Databricks created with the workspace,
only to make metastore-admins its owner. Destroying it would delete every
catalog, schema and table in it, so its resource must keep prevent_destroy.
terraform test can't see lifecycle blocks, so this reads the module source.
"""

import re
import unittest
from pathlib import Path

ACCOUNT = Path(__file__).resolve().parent.parent / "infra" / "account"
MODULE = ACCOUNT / "modules" / "metastore"


def resource_body(text, resource_type, name):
    return block_body(text, rf'resource\s+"{resource_type}"\s+"{name}"\s*\{{')


def block_body(text, pattern):
    match = re.search(pattern, text)
    if not match:
        return None
    depth, i = 1, match.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return text[match.end() : i - 1]


class MetastoreGuard(unittest.TestCase):
    def test_the_metastore_has_prevent_destroy(self):
        text = "\n".join(p.read_text() for p in sorted(MODULE.glob("*.tf")))
        body = resource_body(text, "databricks_metastore", "this")
        self.assertIsNotNone(body, "databricks_metastore.this is missing")
        lifecycle = re.search(r"lifecycle\s*\{([^}]*)\}", body)
        self.assertIsNotNone(lifecycle, "databricks_metastore.this has no lifecycle block")
        self.assertRegex(lifecycle.group(1), r"prevent_destroy\s*=\s*true")

    def test_the_metastore_never_sets_force_destroy(self):
        text = "\n".join(p.read_text() for p in sorted(MODULE.glob("*.tf")))
        self.assertNotRegex(resource_body(text, "databricks_metastore", "this") or "", r"force_destroy\s*=\s*true")


    # prevent_destroy lives in the resource's config: deleting or renaming the
    # module call makes Terraform plan a destroy with no guard left. Removing
    # the metastore from Terraform takes a removed block with destroy = false.
    def test_the_account_root_still_manages_the_metastore_through_the_module(self):
        root = "\n".join(p.read_text() for p in sorted(ACCOUNT.glob("*.tf")))
        module = block_body(root, r'module\s+"metastore"\s*\{')
        self.assertIsNotNone(module, 'infra/account no longer calls module "metastore"')
        self.assertRegex(module, r'source\s*=\s*"\./modules/metastore"')
        imported = block_body(root, r"import\s*\{")
        self.assertIsNotNone(imported, "infra/account no longer imports the metastore")
        self.assertRegex(imported, r"to\s*=\s*module\.metastore\.databricks_metastore\.this")


if __name__ == "__main__":
    unittest.main()
