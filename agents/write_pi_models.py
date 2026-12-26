"""Give plain `pi` the Gemini and Foundry models behind the Unity Gateway.

    python agents/write_pi_models.py [--profile adb-ixian-forge]

Adds the databricks-gemini and databricks-openai providers to
~/.pi/agent/models.json and makes a Gemini model Pi's default in settings.json,
so that Pi, also under Omnigent, doesn't start on a model that skips the
gateway. Everything else in both files is kept. The workspace URL comes from
the Databricks CLI profile, so it isn't committed. Pi runs `ug auth-token` for a token when it
needs one, so the file holds no secret.

This stands in for `ug pi`, which ignores the model sources a published Coding
Agent Configuration names for Pi (#17).

The Claude models are left out. Their provider service relays the caller's
Claude login and refuses requests without one, and Pi sends only a Databricks
token.
"""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

# Each Pi provider: the API it speaks, its path on the gateway, and the model
# services in infra/workspace/modules/gemini and infra/workspace/modules/foundry.
PROVIDERS = {
    "databricks-gemini": {
        "api": "google-generative-ai",
        "path": "gemini/v1beta",
        "models": [
            "adb_ixian_forge.models.gemini-4-argon",
            "adb_ixian_forge.models.gemini-4-carbon",
            "adb_ixian_forge.models.gemini-4-hydrogen",
            "adb_ixian_forge.models.gemini-4-neon",
        ],
    },
    "databricks-openai": {
        "api": "openai-responses",
        "path": "codex/v1",
        "models": [
            "adb_ixian_forge.models.gpt-6-1-sol",
            "adb_ixian_forge.models.gpt-6-astra",
            "adb_ixian_forge.models.gpt-6-luna",
        ],
    },
}

DEFAULT = {"defaultProvider": "databricks-gemini", "defaultModel": "adb_ixian_forge.models.gemini-4-argon"}


class PiModelsError(Exception):
    pass


def read_json(path):
    try:
        config = json.loads(path.read_text()) if path.exists() else {}
    except ValueError as exc:
        raise PiModelsError(f"{path} isn't plain JSON ({exc}). Fix it or move it away first.") from exc
    if not isinstance(config, dict):
        raise PiModelsError(f"{path} isn't a Pi config file. Fix it or move it away first.")
    return config


def write_json(path, config):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")


def write_default(path):
    """Set Pi's default model in path; return whether the file changed."""
    settings = read_json(path)
    if all(settings.get(key) == value for key, value in DEFAULT.items()):
        return False
    write_json(path, {**settings, **DEFAULT})
    return True


def provider(spec, host, profile):
    host = host.rstrip("/")
    return {
        "baseUrl": f"{host}/ai-gateway/{spec['path']}",
        "api": spec["api"],
        # A leading ! makes Pi run the rest and use what it prints.
        "apiKey": "!" + shlex.join(["ug", "auth-token", "--host", host, "--profile", profile]),
        "authHeader": True,
        "models": [{"id": model} for model in spec["models"]],
    }


def write_models(path, host, profile):
    """Add or replace the providers in path; return whether the file changed."""
    config = read_json(path)
    if not isinstance(config.get("providers", {}), dict):
        raise PiModelsError(f"{path} isn't a Pi models file. Fix it or move it away first.")

    wanted = {name: provider(spec, host, profile) for name, spec in PROVIDERS.items()}
    providers = config.setdefault("providers", {})
    if all(providers.get(name) == entry for name, entry in wanted.items()):
        return False
    providers.update(wanted)
    write_json(path, config)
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

    agent = Path.home() / ".pi" / "agent"
    models, settings = agent / "models.json", agent / "settings.json"
    try:
        host = workspace_host(args.profile)
        read_json(settings)  # refuse a bad file before writing either
        results = [(models, write_models(models, host, args.profile)), (settings, write_default(settings))]
    except PiModelsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for path, changed in results:
        print(f"Wrote {path}." if changed else f"{path} is already up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
