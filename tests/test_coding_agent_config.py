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
CODEX = "CODING_AGENT_CODEX"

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

# Keys ug owns in Codex's requirements.toml and config.toml, as dotted paths.
# With Smart Routing and tracing on, all of them are reserved. From ug's
# ownership table for Codex (ucode/ownership/codex.toml in unity-gateway).
UG_RESERVED_CODEX = {
    "requirements": {
        "model_provider",
        "model_providers",
        "model_catalog_json",
        "models.new_thread",
        "config_server",
        "otel.trace_exporter",
        "allow_managed_hooks_only",
        "features.hooks",
    },
    "config": {
        "model_provider",
        "model_providers.Databricks",
        "model",
        "model_catalog_json",
    },
}

# Each agent's models, all model services in adb_ixian_forge.models (ADR-0007).
# Claude Code speaks only the Anthropic Messages API, which Unity Gateway won't
# translate to an OpenAI model behind a model provider service (#16), so it gets
# Claude models, relayed through the caller's own subscription because
# Databricks blocks the system.ai ones. Codex speaks the OpenAI Responses API
# and gets the OpenAI models in Microsoft Foundry.
CANDIDATE_PREFIX = {
    CLAUDE_CODE: "adb_ixian_forge.models.claude-",
    CODEX: "adb_ixian_forge.models.gpt-",
}


def load():
    return json.loads(CONFIG.read_text())


def numbers(value):
    """Every number anywhere in a JSON value; booleans aren't numbers here."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from numbers(item)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield value


def agent(config, name):
    return next(a["config"] for a in config["enabled_agents"] if a["agent"] == name)


def claude_code(config):
    return agent(config, CLAUDE_CODE)


def codex(config):
    return agent(config, CODEX)


def dotted_paths(table, prefix=""):
    for key, value in table.items():
        path = f"{prefix}{key}"
        yield path
        if isinstance(value, dict):
            yield from dotted_paths(value, f"{path}.")


class CodingAgentConfig(unittest.TestCase):
    def test_the_agents_are_claude_code_and_codex_and_claude_code_is_the_default(self):
        config = load()
        self.assertEqual([a["agent"] for a in config["enabled_agents"]], [CLAUDE_CODE, CODEX])
        self.assertEqual(config["default_agent"], CLAUDE_CODE)

    def test_the_file_has_no_duplicate_keys(self):
        # json.loads keeps the last of two equal keys, so a misplaced agent
        # entry silently replaces another instead of failing.
        def no_duplicates(pairs):
            keys = [key for key, _ in pairs]
            self.assertEqual(len(keys), len(set(keys)), keys)
            return dict(pairs)

        json.loads(CONFIG.read_text(), object_pairs_hook=no_duplicates)

    def test_every_agent_has_smart_routing_off_and_tracing_on(self):
        # Smart Routing can't work yet: Databricks blocks the model that makes
        # its routing decisions, system.ai.openjev-qwen35-4b (#16).
        config = load()
        for name in CANDIDATE_PREFIX:
            with self.subTest(agent=name):
                self.assertEqual(agent(config, name)["smart_routing"], {"enabled": False})
                self.assertEqual(agent(config, name)["tracing"], {"enabled": True})

    def test_every_agent_has_exactly_one_model_source(self):
        config = load()
        for name in CANDIDATE_PREFIX:
            with self.subTest(agent=name):
                self.assertEqual(list(agent(config, name)["models"]), ["sources"])

    def test_the_smart_routing_candidates_are_exact_names_of_models_the_agent_can_call(self):
        # Every candidate needs EXECUTE (the publish task checks it). Each is
        # one exact three-part model service name: a wildcard, or a four-part
        # name that reaches past a model service into a whole provider, would
        # let new models into routing unreviewed.
        config = load()
        for name, prefix in CANDIDATE_PREFIX.items():
            sources = agent(config, name)["models"]["sources"]
            self.assertTrue(sources)
            for source in sources:
                with self.subTest(agent=name, source=source):
                    self.assertTrue(source.startswith(prefix))
                    self.assertNotIn("*", source)
                    self.assertEqual(len(source.split(".")), 3)

    def test_the_claude_models_are_claude_code_candidates(self):
        # The model services in infra/workspace/modules/anthropic.
        self.assertEqual(
            claude_code(load())["models"]["sources"],
            [
                "adb_ixian_forge.models.claude-opus-5-6",
                "adb_ixian_forge.models.claude-sonnet-5-6",
                "adb_ixian_forge.models.claude-haiku-5-5",
            ],
        )

    def test_the_foundry_models_are_codex_candidates(self):
        # issue #16: gpt-6.1-sol, gpt-6-astra and gpt-6-luna in Microsoft
        # Foundry, each behind a model service with exactly one destination
        # (infra/workspace/modules/foundry).
        self.assertEqual(
            codex(load())["models"]["sources"],
            [
                "adb_ixian_forge.models.gpt-6-1-sol",
                "adb_ixian_forge.models.gpt-6-astra",
                "adb_ixian_forge.models.gpt-6-luna",
            ],
        )

    def test_the_default_models_are_candidates(self):
        config = load()
        for name in CANDIDATE_PREFIX:
            settings = agent(config, name)
            for key, model in settings["default_models"].items():
                with self.subTest(agent=name, key=key):
                    self.assertIn(model, settings["models"]["sources"])

    def test_mcp_servers_come_from_system_ai(self):
        self.assertEqual(load()["mcp_servers"], {"sources": ["system.ai.*"]})

    def test_no_skills_until_they_are_published_to_unity_catalog(self):
        # Issue #13 publishes the Databricks agent skills to adb_ixian_forge.skills.
        self.assertNotIn("skills", load())

    def test_managed_settings_leave_ug_reserved_keys_alone(self):
        settings = claude_code(load())["agent_native_config"]["claude_code"]["managed_settings"]
        self.assertFalse(UG_RESERVED_SETTINGS & settings.keys())
        self.assertFalse([k for k in settings.get("env", {}) if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "OTEL_"))])

    def test_codex_settings_leave_ug_reserved_keys_alone(self):
        native = codex(load())["agent_native_config"]["codex"]
        for section, reserved in UG_RESERVED_CODEX.items():
            paths = set(dotted_paths(native.get(section, {})))
            with self.subTest(section=section):
                self.assertFalse(reserved & paths)

    def test_codex_settings_hold_no_numbers(self):
        # The published configuration returns 4 as 4.0, and ug writes that to
        # /etc/codex. Codex refuses a float where it wants an integer, so
        # `ug codex` can't start.
        self.assertEqual(list(numbers(codex(load())["agent_native_config"]["codex"])), [])

    def test_both_laptops_get_the_databricks_skills_plugin(self):
        # Until #13, the Databricks agent skills come from the plugin.
        settings = claude_code(load())["agent_native_config"]["claude_code"]["managed_settings"]
        self.assertIs(settings["enabledPlugins"].get("databricks@claude-plugins-official"), True)
        self.assertIn("claude-plugins-official", settings["extraKnownMarketplaces"])


if __name__ == "__main__":
    unittest.main()
