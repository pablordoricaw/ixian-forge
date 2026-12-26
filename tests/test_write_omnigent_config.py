"""The Omnigent task makes a Local Host's sessions go through the Unity Gateway.

These checks run the task against a temporary HOME.
"""

import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agents"))

from write_omnigent_config import OmniConfigError, write_config  # noqa: E402

HOST = "https://adb-1234567890123456.7.azuredatabricks.net"


class WriteOmnigentConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / ".omnigent" / "config.yaml"

    def existing(self, text):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text)

    def config(self):
        return yaml.safe_load(self.path.read_text())

    def test_the_server_is_the_workspace(self):
        write_config(self.path, HOST + "/")
        self.assertEqual(self.config()["server"], f"{HOST}/api/2.0/omnigent")

    def test_claude_code_and_codex_start_through_ug(self):
        write_config(self.path, HOST)
        harness = self.config()["harness"]
        self.assertEqual(harness["claude-native"], {"command": "ug", "args": ["claude", "--skip-preflight"]})
        self.assertEqual(
            harness["codex-native"]["app_server"], {"command": "ug", "args": ["codex", "--skip-preflight"]}
        )

    def test_the_web_ui_is_told_what_codex_and_pi_use(self):
        write_config(self.path, HOST)
        providers = self.config()["providers"]
        self.assertEqual(providers["Ixian Forge (ug)"]["model_provider"], "Databricks")
        self.assertEqual(providers["pi-own"], {"kind": "subscription", "cli": "pi", "default": ["pi"]})

    def test_another_default_for_codex_or_pi_gives_way(self):
        self.existing(
            "providers:\n"
            "  codex: {kind: subscription, cli: codex, default: true}\n"
            "  mine: {kind: gateway, default: [anthropic, openai, pi]}\n"
        )
        write_config(self.path, HOST)
        providers = self.config()["providers"]
        self.assertNotIn("default", providers["codex"])
        self.assertEqual(providers["mine"]["default"], ["anthropic"])

    def test_what_omnigent_and_the_operator_wrote_is_kept(self):
        self.existing(
            "host: {host_id: abc, name: laptop}\n"
            "providers: {claude: {kind: subscription, cli: claude}}\n"
            "harness: {pi-native: {command: pi}, codex-native: {args: [--x]}}\n"
        )
        write_config(self.path, HOST)
        config = self.config()
        self.assertEqual(config["host"], {"host_id": "abc", "name": "laptop"})
        self.assertEqual(config["providers"]["claude"]["kind"], "subscription")
        self.assertEqual(config["harness"]["pi-native"], {"command": "pi"})
        self.assertEqual(config["harness"]["codex-native"]["args"], ["--x"])

    def test_a_default_harness_is_kept(self):
        self.existing("harness: claude\n")
        write_config(self.path, HOST)
        self.assertEqual(self.config()["harness"]["default"], "claude")

    def test_a_second_run_changes_nothing(self):
        self.assertTrue(write_config(self.path, HOST))
        self.assertFalse(write_config(self.path, HOST))

    def test_a_file_it_cannot_read_is_refused_and_left_alone(self):
        for text in ("a: [", "- a\n", "harness: [a]\n", "providers: [a]\n"):
            with self.subTest(text=text):
                self.existing(text)
                with self.assertRaises(OmniConfigError):
                    write_config(self.path, HOST)
                self.assertEqual(self.path.read_text(), text)


if __name__ == "__main__":
    unittest.main()
