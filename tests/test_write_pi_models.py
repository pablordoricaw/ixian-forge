"""The Pi task gives plain `pi` the Gemini and Foundry models behind the Unity Gateway.

`ug pi` can't: ug ignores the model sources a published configuration names for
Pi (#17). These checks run the task against a temporary HOME.
"""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "agents"))

from write_pi_models import PiModelsError, write_default, write_models  # noqa: E402

HOST = "https://adb-1234567890123456.7.azuredatabricks.net"


class WritePiModels(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / ".pi" / "agent" / "models.json"

    def existing(self, text):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(text)

    def provider(self, name="databricks-gemini"):
        return json.loads(self.path.read_text())["providers"][name]

    def test_pi_calls_gemini_through_the_unity_gateway(self):
        write_models(self.path, HOST + "/", "adb-ixian-forge")
        self.assertEqual(self.provider()["api"], "google-generative-ai")
        self.assertEqual(self.provider()["baseUrl"], f"{HOST}/ai-gateway/gemini/v1beta")
        self.assertIs(self.provider()["authHeader"], True)

    def test_pi_calls_foundry_through_the_unity_gateway(self):
        write_models(self.path, HOST + "/", "adb-ixian-forge")
        foundry = self.provider("databricks-openai")
        self.assertEqual(foundry["api"], "openai-responses")
        self.assertEqual(foundry["baseUrl"], f"{HOST}/ai-gateway/codex/v1")
        self.assertIs(foundry["authHeader"], True)

    def test_the_foundry_models_are_the_model_services_terraform_creates(self):
        module = (REPO / "infra/workspace/modules/foundry/main.tf").read_text()
        deployments = re.search(r"^  deployments = \{\n(.*?)^  \}$", module, re.M | re.S).group(1)
        created = re.findall(r'= "(.+)"$', deployments, re.M)
        write_models(self.path, HOST, "adb-ixian-forge")
        self.assertEqual(
            [model["id"] for model in self.provider("databricks-openai")["models"]],
            [f"adb_ixian_forge.models.{model}" for model in created],
        )

    def test_the_claude_models_are_left_out(self):
        # Their provider service only takes requests that carry a Claude login.
        write_models(self.path, HOST, "adb-ixian-forge")
        self.assertEqual(
            set(json.loads(self.path.read_text())["providers"]), {"databricks-gemini", "databricks-openai"}
        )

    def test_the_gemini_models_are_the_model_services_terraform_creates(self):
        module = (REPO / "infra/workspace/modules/gemini/main.tf").read_text()
        created = json.loads(re.search(r"^  models = (\[.*\])$", module, re.M).group(1))
        write_models(self.path, HOST, "adb-ixian-forge")
        self.assertEqual(
            [model["id"] for model in self.provider()["models"]],
            [f"adb_ixian_forge.models.{model}" for model in created],
        )

    def test_the_file_holds_a_command_that_gets_a_token_not_a_token(self):
        write_models(self.path, HOST, "adb-ixian-forge")
        for name in ("databricks-gemini", "databricks-openai"):
            with self.subTest(provider=name):
                self.assertEqual(
                    self.provider(name)["apiKey"], f"!ug auth-token --host {HOST} --profile adb-ixian-forge"
                )

    def test_other_providers_and_settings_are_kept(self):
        self.existing('{"other": 1, "providers": {"mine": {"api": "x"}, "databricks-gemini": {"stale": true}}}')
        write_models(self.path, HOST, "adb-ixian-forge")
        written = json.loads(self.path.read_text())
        self.assertEqual(written["other"], 1)
        self.assertEqual(written["providers"]["mine"], {"api": "x"})
        self.assertNotIn("stale", self.provider())

    def test_pi_starts_on_a_model_behind_the_gateway(self):
        write_models(self.path, HOST, "adb-ixian-forge")
        settings = self.path.with_name("settings.json")
        settings.write_text('{"theme": "dark", "defaultProvider": "anthropic"}')
        self.assertTrue(write_default(settings))
        written = json.loads(settings.read_text())
        self.assertEqual(written["theme"], "dark")
        self.assertIn(written["defaultModel"], [m["id"] for m in self.provider(written["defaultProvider"])["models"]])
        self.assertFalse(write_default(settings))

    def test_a_second_run_changes_nothing(self):
        self.assertTrue(write_models(self.path, HOST, "adb-ixian-forge"))
        self.assertFalse(write_models(self.path, HOST, "adb-ixian-forge"))

    def test_a_file_it_cannot_read_is_refused_and_left_alone(self):
        for text in ("{ // a comment\n}", "[]", '{"providers": []}'):
            with self.subTest(text=text):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(text)
                with self.assertRaises(PiModelsError):
                    write_models(self.path, HOST, "adb-ixian-forge")
                self.assertEqual(self.path.read_text(), text)


if __name__ == "__main__":
    unittest.main()
