"""The committed coding agent configuration matches issues #8 and #16.

agents/coding-agent-config.json is what `mise run agents:publish` sends to the
workspace and what ug applies on every Local Host. The server checks its shape
at publish time; these checks pin the choices the server can't know about.
"""

import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "agents" / "coding-agent-config.json"

CLAUDE_CODE = "CODING_AGENT_CLAUDE_CODE"

# The Claude models in system.ai, and the model services for external models
# that the workspace root creates (ADR-0007).
REVIEWED_SOURCE_PREFIXES = ("system.ai.claude-", "adb_ixian_forge.models.")

# Keys ug writes into Claude Code's managed settings itself. A value the config
# sets for them is skipped without an error, so it must not be there at all.
# From "Keys controlled by ug" in
# https://docs.databricks.com/aws/en/ai-gateway/coding-agent-claude-code-settings
UG_RESERVED_SETTINGS = {
    "apiKeyHelper",
    "awsAuthRefresh",
    "awsCredentialExport",
    "forceLoginMethod",
    "gcpAuthRefresh",
    "managedMcpServers",
    "availableModels",
    "enforceAvailableModels",
    "modelPicker",
    "otelHeadersHelper",
}


def load():
    return json.loads(CONFIG.read_text())


def claude_code(config):
    return next(a["config"] for a in config["enabled_agents"] if a["agent"] == CLAUDE_CODE)


class CodingAgentConfig(unittest.TestCase):
    def test_claude_code_is_the_only_agent_and_the_default(self):
        config = load()
        self.assertEqual([a["agent"] for a in config["enabled_agents"]], [CLAUDE_CODE])
        self.assertEqual(config["default_agent"], CLAUDE_CODE)

    def test_claude_code_has_smart_routing_and_tracing_on(self):
        agent = claude_code(load())
        self.assertEqual(agent["smart_routing"], {"enabled": True})
        self.assertEqual(agent["tracing"], {"enabled": True})

    def test_the_smart_routing_candidates_are_exact_names_of_reviewed_models(self):
        # Every candidate needs EXECUTE (the publish task checks it). The
        # candidates are the system.ai Claude models and the model services in
        # adb_ixian_forge.models, which the workspace root puts in front of
        # external providers (ADR-0007). Each is one exact three-part model
        # service name: a wildcard, or a four-part name that reaches past a
        # model service into a whole provider, would let new models into
        # routing unreviewed.
        sources = claude_code(load())["models"]["sources"]
        self.assertTrue(sources)
        for source in sources:
            with self.subTest(source=source):
                self.assertTrue(source.startswith(REVIEWED_SOURCE_PREFIXES))
                self.assertNotIn("*", source)
                self.assertEqual(len(source.split(".")), 3)

    def test_the_foundry_models_are_smart_routing_candidates(self):
        # issue #16: gpt-6.1-sol, gpt-6-astra and gpt-6-luna in Microsoft
        # Foundry, each behind a model service with exactly one destination
        # (infra/workspace/modules/foundry).
        sources = claude_code(load())["models"]["sources"]
        for source in (
            "adb_ixian_forge.models.gpt-6-1-sol",
            "adb_ixian_forge.models.gpt-6-astra",
            "adb_ixian_forge.models.gpt-6-luna",
        ):
            with self.subTest(source=source):
                self.assertIn(source, sources)

    def test_the_default_models_are_claude(self):
        # Smart Routing picks a model per subagent task only. The first prompt
        # and every default stay on Claude models.
        for key, model in claude_code(load())["default_models"].items():
            with self.subTest(key=key):
                self.assertTrue(model.startswith("system.ai.claude-"))

    def test_claude_code_has_exactly_one_model_source(self):
        self.assertEqual(list(claude_code(load())["models"]), ["sources"])

    def test_the_default_models_are_candidates(self):
        agent = claude_code(load())
        for key, model in agent["default_models"].items():
            with self.subTest(key=key):
                self.assertIn(model, agent["models"]["sources"])

    def test_mcp_servers_come_from_system_ai(self):
        self.assertEqual(load()["mcp_servers"], {"sources": ["system.ai.*"]})

    def test_no_skills_until_they_are_published_to_unity_catalog(self):
        # Issue #13 publishes the Databricks agent skills to adb_ixian_forge.skills.
        self.assertNotIn("skills", load())

    def test_managed_settings_leave_ug_reserved_keys_alone(self):
        settings = claude_code(load())["agent_native_config"]["claude_code"]["managed_settings"]
        self.assertFalse(UG_RESERVED_SETTINGS & settings.keys())
        self.assertFalse([k for k in settings.get("env", {}) if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "OTEL_"))])

    def test_both_laptops_get_the_databricks_skills_plugin(self):
        # Until #13, the Databricks agent skills come from the plugin.
        settings = claude_code(load())["agent_native_config"]["claude_code"]["managed_settings"]
        self.assertIs(settings["enabledPlugins"].get("databricks@claude-plugins-official"), True)
        self.assertIn("claude-plugins-official", settings["extraKnownMarketplaces"])


if __name__ == "__main__":
    unittest.main()
