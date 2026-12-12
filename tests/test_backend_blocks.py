"""Every Terraform root's committed backend block is complete and holds no secret.

The repo is public and backend config is committed (ADR-0003), so each root
must name its full azurerm backend, reach it through Entra ID, and never carry
a key, token or client secret.
"""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INFRA = REPO / "infra"

STATE_BACKEND = {
    "resource_group_name": "rg-ixian-forge-tfstate",
    "storage_account_name": "stixianforgetfstate",
    "container_name": "tfstate",
}

SECRET_ARGUMENTS = {
    "access_key",
    "sas_token",
    "client_secret",
    "client_certificate",
    "client_certificate_password",
    "client_certificate_path",
    "oidc_token",
    "ado_pipeline_service_connection_id",
}


def roots():
    """Directories directly under infra/ that hold .tf files. Child modules
    (infra/<root>/modules/...) share their root's state and have no backend."""
    return sorted({p.parent for p in INFRA.glob("*/*.tf")})


def committed_tf_files(root):
    # *_override.tf is gitignored and local-only (the bootstrap's first run).
    return [p for p in sorted(root.glob("*.tf")) if not p.name.endswith("override.tf")]


def backend_blocks(root):
    """Body text of every `backend "azurerm" { ... }` block in the root."""
    blocks = []
    for path in committed_tf_files(root):
        text = path.read_text()
        for match in re.finditer(r'backend\s+"(\w+)"\s*\{', text):
            depth, i = 1, match.end()
            while depth:
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
            blocks.append((match.group(1), text[match.end() : i - 1]))
    return blocks


def arguments(body):
    return {
        m.group(1): m.group(2).strip()
        for m in re.finditer(r"^\s*(\w+)\s*=\s*(.+?)\s*$", body, re.MULTILINE)
    }


class BackendBlocks(unittest.TestCase):
    def test_there_are_roots(self):
        self.assertIn(INFRA / "bootstrap", roots())

    def test_the_account_root_is_a_root(self):
        self.assertIn(INFRA / "account", roots())

    def test_the_workspace_root_is_a_root(self):
        self.assertIn(INFRA / "workspace", roots())

    def test_the_gcp_root_is_a_root(self):
        self.assertIn(INFRA / "gcp", roots())

    def test_child_modules_are_not_roots(self):
        self.assertFalse([r for r in roots() if "modules" in r.parts])

    def test_each_root_has_one_azurerm_backend(self):
        for root in roots():
            with self.subTest(root=root.name):
                self.assertEqual([t for t, _ in backend_blocks(root)], ["azurerm"])

    def test_each_backend_names_the_state_account_with_entra_auth(self):
        for root in roots():
            for _, body in backend_blocks(root):
                args = arguments(body)
                with self.subTest(root=root.name):
                    for name, value in STATE_BACKEND.items():
                        self.assertEqual(args.get(name), f'"{value}"', name)
                    self.assertEqual(args.get("key"), f'"{root.name}.tfstate"')
                    self.assertEqual(args.get("use_azuread_auth"), "true")

    def test_no_backend_carries_a_secret(self):
        for root in roots():
            for _, body in backend_blocks(root):
                with self.subTest(root=root.name):
                    self.assertFalse(SECRET_ARGUMENTS & arguments(body).keys())

    def test_state_keys_are_unique(self):
        keys = [arguments(b).get("key") for r in roots() for _, b in backend_blocks(r)]
        self.assertEqual(len(keys), len(set(keys)))


if __name__ == "__main__":
    unittest.main()
