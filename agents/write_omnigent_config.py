# /// script
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Point Omnigent on this Local Host at the workspace, through the Unity Gateway.

    uv run agents/write_omnigent_config.py [--profile adb-ixian-forge]

Sets the server, makes Claude Code and Codex sessions start through `ug`, and
tells Omnigent what Codex and Pi use, in ~/.omnigent/config.yaml. Keeps
everything else in the file. The file isn't
linked from the repo: Omnigent writes this laptop's host id into it. The
workspace URL comes from the Databricks CLI profile, so it isn't committed.

Claude Code needs `ug claude`: its models relay the Claude subscription through
a proxy that runs only while ug does (ADR-0007).

Without a provider entry each, the web UI shows Codex and Pi as not configured:
Omnigent looks for a Codex login and doesn't see the gateway ug set in
/etc/codex. The Codex entry names that gateway's provider, and the Pi entry
leaves Pi with its own models (write_pi_models.py).
"""

import argparse
import sys
from pathlib import Path

import yaml

from write_pi_models import PiModelsError, workspace_host

# --skip-preflight: trust the earlier `ug configure` instead of re-validating on every launch.
CLAUDE = {"command": "ug", "args": ["claude", "--skip-preflight"]}
CODEX_APP_SERVER = {"command": "ug", "args": ["codex", "--skip-preflight"]}
PROVIDERS = {
    # "Databricks" is the [model_providers] id ug writes for Codex.
    # Omnigent lists the entry by its name, title-cased: "Ixian Forge (Ug)".
    "Ixian Forge (ug)": {
        "kind": "cli-config",
        "cli": "codex",
        "model_provider": "Databricks",
        "default": True,
    },
    "pi-own": {"kind": "subscription", "cli": "pi", "default": ["pi"]},
}


class OmniConfigError(Exception):
    pass


def without_our_defaults(entry):
    """Another provider's entry without its claim to be the default for Codex or Pi.

    Omnigent refuses two defaults for one of them.
    """
    default = entry.get("default") if isinstance(entry, dict) else None
    if not default:
        return entry
    scopes = [default] if isinstance(default, str) else default
    if entry.get("cli") in ("codex", "pi"):
        kept = []
    elif isinstance(scopes, list):
        kept = [scope for scope in scopes if scope not in ("openai", "pi")]
        if kept == scopes:
            return entry
    else:
        return entry
    rest = {key: value for key, value in entry.items() if key != "default"}
    return {**rest, "default": kept} if kept else rest


def write_config(path, host):
    """Set our keys in path; return whether the file changed."""
    try:
        config = yaml.safe_load(path.read_text()) if path.exists() else None
    except yaml.YAMLError as exc:
        raise OmniConfigError(f"{path} isn't YAML ({exc}). Fix it or move it away first.") from exc
    config = {} if config is None else config
    if not isinstance(config, dict):
        raise OmniConfigError(f"{path} isn't an Omnigent config. Fix it or move it away first.")

    # A plain string under harness names the default harness.
    harness = config.get("harness") or {}
    if isinstance(harness, str):
        harness = {"default": harness}
    codex = harness.get("codex-native") if isinstance(harness, dict) else None
    if not isinstance(harness, dict) or not isinstance(codex or {}, dict):
        raise OmniConfigError(f"{path} has a harness section Omnigent can't read. Fix it first.")

    providers = config.get("providers") or {}
    if not isinstance(providers, dict):
        raise OmniConfigError(f"{path} has a providers section Omnigent can't read. Fix it first.")

    wanted = {
        **config,
        "providers": {**{name: without_our_defaults(e) for name, e in providers.items()}, **PROVIDERS},
        "server": f"{host.rstrip('/')}/api/2.0/omnigent",
        "harness": {
            **harness,
            "claude-native": CLAUDE,
            "codex-native": {**(codex or {}), "app_server": CODEX_APP_SERVER},
        },
    }
    if wanted == config:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(wanted, sort_keys=True))
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--profile", default="adb-ixian-forge")
    args = parser.parse_args(argv)

    path = Path.home() / ".omnigent" / "config.yaml"
    try:
        changed = write_config(path, workspace_host(args.profile))
    except (OmniConfigError, PiModelsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {path}. Restart a running host to apply it." if changed else f"{path} is already up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
