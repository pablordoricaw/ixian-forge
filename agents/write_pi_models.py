"""Give plain `pi` the Gemini models behind the Unity Gateway.

    python agents/write_pi_models.py [--profile adb-ixian-forge]

Adds a databricks-gemini provider to ~/.pi/agent/models.json and keeps
everything else in the file. The workspace URL comes from the Databricks CLI
profile, so it isn't committed. Pi runs `ug auth-token` for a token when it
needs one, so the file holds no secret.

This stands in for `ug pi`, which ignores the model sources a published Coding
Agent Configuration names for Pi (#17).
"""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

PROVIDER = "databricks-gemini"

# The model services in infra/workspace/modules/gemini.
MODELS = [
    "adb_ixian_forge.models.gemini-4-argon",
    "adb_ixian_forge.models.gemini-4-carbon",
    "adb_ixian_forge.models.gemini-4-hydrogen",
    "adb_ixian_forge.models.gemini-4-neon",
]


class PiModelsError(Exception):
    pass


def provider(host, profile):
    host = host.rstrip("/")
    return {
        "baseUrl": f"{host}/ai-gateway/gemini/v1beta",
        "api": "google-generative-ai",
        # A leading ! makes Pi run the rest and use what it prints.
        "apiKey": "!" + shlex.join(["ug", "auth-token", "--host", host, "--profile", profile]),
        "authHeader": True,
        "models": [{"id": model} for model in MODELS],
    }


def write_models(path, host, profile):
    """Add or replace the provider in path; return whether the file changed."""
    try:
        config = json.loads(path.read_text()) if path.exists() else {}
    except ValueError as exc:
        raise PiModelsError(f"{path} isn't plain JSON ({exc}). Fix it or move it away first.") from exc
    if not isinstance(config, dict) or not isinstance(config.get("providers", {}), dict):
        raise PiModelsError(f"{path} isn't a Pi models file. Fix it or move it away first.")

    wanted = provider(host, profile)
    providers = config.setdefault("providers", {})
    if providers.get(PROVIDER) == wanted:
        return False
    providers[PROVIDER] = wanted
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")
    return True


def workspace_host(profile):
    result = subprocess.run(
        ["databricks", "auth", "describe", "-p", profile, "-o", "json"], capture_output=True, text=True
    )
    try:
        host = json.loads(result.stdout)["details"]["host"]
    except (ValueError, KeyError, TypeError):
        host = None
    if result.returncode != 0 or not host:
        raise PiModelsError(
            f"no workspace URL from the Databricks CLI profile {profile}. "
            f"Sign in with `databricks auth login --profile {profile}`. {result.stderr.strip()}".rstrip()
        )
    return host


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--profile", default="adb-ixian-forge")
    args = parser.parse_args(argv)

    path = Path.home() / ".pi" / "agent" / "models.json"
    try:
        changed = write_models(path, workspace_host(args.profile), args.profile)
    except PiModelsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {path}." if changed else f"{path} is already up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
