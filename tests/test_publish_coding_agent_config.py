"""Publishing the coding agent configuration creates it once, then updates it.

The workspace holds at most one configuration. These checks run publish()
against a fake workspace that answers like the coding-agent-configs API does
(as ug's own client reads it: https://github.com/databricks/unity-gateway,
src/ucode/databricks.py).
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agents"))

from publish_coding_agent_config import PublishError, publish  # noqa: E402

CONFIG = {
    "default_agent": "CODING_AGENT_CLAUDE_CODE",
    "enabled_agents": [
        {
            "agent": "CODING_AGENT_CLAUDE_CODE",
            "config": {"models": {"sources": ["system.ai.claude-sonnet-5-5"]}},
        }
    ],
    "mcp_servers": {"sources": ["system.ai.*"]},
}

COLLECTION = "/api/ai-gateway/v2/coding-agent-configs"


class FakeWorkspace:
    """Answers the calls publish() makes, and records the writes."""

    def __init__(self, published=(), executable=("system.ai.claude-sonnet-5-5",)):
        self.published = [dict(c) for c in published]
        self.executable = set(executable)
        self.writes = []

    def get(self, path):
        assert path == COLLECTION, path
        return {"coding_agent_configs": self.published} if self.published else {}

    def post(self, path, body):
        self.writes.append(("POST", path, body))
        return {**body, "name": "coding-agent-configs/new-id"}

    def patch(self, path, body):
        self.writes.append(("PATCH", path, body))
        return body

    def can_execute(self, model_service):
        return model_service in self.executable


class Publish(unittest.TestCase):
    def test_a_workspace_without_a_configuration_gets_it_created(self):
        workspace = FakeWorkspace()
        result = publish(CONFIG, workspace)
        self.assertEqual(workspace.writes, [("POST", COLLECTION, CONFIG)])
        self.assertEqual(result["name"], "coding-agent-configs/new-id")

    def test_a_published_configuration_is_updated_in_place(self):
        workspace = FakeWorkspace(published=[{"name": "coding-agent-configs/abc", "default_agent": "CODING_AGENT_CODEX"}])
        publish(CONFIG, workspace)
        self.assertEqual(
            workspace.writes,
            [
                (
                    "PATCH",
                    "/api/ai-gateway/v2/coding-agent-configs/abc"
                    "?update_mask=default_agent%2Cenabled_agents%2Cmcp_servers%2Cskills%2Csmart_defaults",
                    {**CONFIG, "name": "coding-agent-configs/abc"},
                )
            ],
        )

    def test_a_configuration_named_by_bare_id_is_updated_at_its_resource_path(self):
        workspace = FakeWorkspace(published=[{"name": "abc"}])
        publish(CONFIG, workspace)
        method, path, body = workspace.writes[0]
        self.assertEqual(method, "PATCH")
        self.assertTrue(path.startswith("/api/ai-gateway/v2/coding-agent-configs/abc?"), path)
        self.assertEqual(body["name"], "abc")

    def test_more_than_one_published_configuration_is_refused(self):
        workspace = FakeWorkspace(published=[{"name": "coding-agent-configs/a"}, {"name": "coding-agent-configs/b"}])
        with self.assertRaises(PublishError):
            publish(CONFIG, workspace)
        self.assertEqual(workspace.writes, [])

    def test_a_candidate_model_the_operator_cannot_execute_stops_the_publish(self):
        # Smart Routing fails at launch if any candidate lacks EXECUTE.
        workspace = FakeWorkspace(executable=())
        with self.assertRaisesRegex(PublishError, "system.ai.claude-sonnet-5-5"):
            publish(CONFIG, workspace)
        self.assertEqual(workspace.writes, [])


if __name__ == "__main__":
    unittest.main()
