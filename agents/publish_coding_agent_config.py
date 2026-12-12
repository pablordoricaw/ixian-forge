"""Publish the coding agent configuration to the workspace.

    python agents/publish_coding_agent_config.py [config.json] [--profile adb-ixian-forge]

The workspace holds one configuration: the first run creates it, later runs
update it in place. Neither Terraform nor the Databricks SDK covers the
coding-agent-configs API, so this goes through `databricks api` as the
Operator, who is workspace admin. The request shapes follow ug's own client
(https://github.com/databricks/unity-gateway, src/ucode/databricks.py).
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

COLLECTION = "/api/ai-gateway/v2/coding-agent-configs"

# Every top-level field the configuration may set. The server merges per path,
# so naming them all lets a field removed from the file be cleared.
UPDATE_MASK = ("default_agent", "enabled_agents", "mcp_servers", "skills", "smart_defaults")


class PublishError(Exception):
    pass


def candidate_models(config):
    return [
        source
        for agent in config.get("enabled_agents", [])
        for source in agent.get("config", {}).get("models", {}).get("sources", [])
    ]


def publish(config, workspace):
    """Create or update the workspace's configuration; return what the API returned.

    workspace answers get(path), post(path, body), patch(path, body) and
    can_execute(model_service)."""
    missing = [m for m in candidate_models(config) if not workspace.can_execute(m)]
    if missing:
        raise PublishError(
            "The Operator lacks EXECUTE on " + ", ".join(missing)
            + ". Smart Routing fails at launch without it."
        )

    published = workspace.get(COLLECTION).get("coding_agent_configs") or []
    if len(published) > 1:
        names = ", ".join(c.get("name", "?") for c in published)
        raise PublishError(f"The workspace has more than one coding agent configuration ({names}).")
    if not published:
        return workspace.post(COLLECTION, config)

    # The API names it coding-agent-configs/<id>; the path takes the id.
    name = published[0]["name"]
    path = f"{COLLECTION}/{name.rsplit('/', 1)[-1]}?" + urlencode(
        {"update_mask": ",".join(UPDATE_MASK)}
    )
    return workspace.patch(path, {**config, "name": name})


class CliWorkspace:
    """The workspace through the Databricks CLI, signed in as the Operator."""

    def __init__(self, profile):
        self.profile = profile
        self._me = None

    def _run(self, *args, body=None):
        command = ["databricks", *args, "-p", self.profile, "-o", "json"]
        if body is not None:
            command += ["--json", json.dumps(body)]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            raise PublishError(f"{' '.join(args[:3])} failed: {result.stderr.strip()}")
        return json.loads(result.stdout or "{}")

    def get(self, path):
        return self._run("api", "get", path)

    def post(self, path, body):
        return self._run("api", "post", path, body=body)

    def patch(self, path, body):
        return self._run("api", "patch", path, body=body)

    def can_execute(self, model_service):
        if self._me is None:
            self._me = self._run("current-user", "me")["userName"]
        grants = self._run("grants", "get-effective", "model_service", model_service, "--principal", self._me)
        return any(
            privilege.get("privilege") in ("EXECUTE", "ALL_PRIVILEGES")
            for assignment in grants.get("privilege_assignments", [])
            for privilege in assignment.get("privileges", [])
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("config", nargs="?", default=Path(__file__).with_name("coding-agent-config.json"), type=Path)
    parser.add_argument("--profile", default="adb-ixian-forge")
    args = parser.parse_args(argv)

    try:
        result = publish(json.loads(args.config.read_text()), CliWorkspace(args.profile))
    except PublishError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Published {result.get('name', 'the coding agent configuration')}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
