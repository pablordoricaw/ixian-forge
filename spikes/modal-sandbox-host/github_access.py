"""Gives git and gh the agent's GitHub token, fetched from Unity Catalog on every use.

    github_access.py credential get    git's credential helper (set up in the Dockerfile)
    github_access.py gh ...            run gh, signed in (the gh wrapper)

The token goes only to the process that asked: over git's credential protocol,
or in the environment of one gh process. Nothing here prints it or writes it to
disk. The agent can still read it, because sp-cloud-agents may read the secret.
"""

import os
import re
import sys
from pathlib import Path

from sandbox_host import SandboxHostError, databricks, github_secret_file

GH = "/opt/gh/bin/gh"
# The CLI retries a failed connection for minutes; Codex's sandbox has no network.
TIMEOUT_S = 30


def github_token():
    try:
        name = github_secret_file(Path.home()).read_text().strip()
    except OSError as exc:
        raise SandboxHostError("this sandbox was started without a GitHub secret's name.") from exc
    try:
        secret = databricks("secrets-uc", "get-secret", name, "--include-value", timeout=TIMEOUT_S)
    except SandboxHostError as exc:
        raise SandboxHostError(
            f"couldn't read the GitHub token from {name}. This needs network access, "
            f"and READ SECRET on the secret for sp-cloud-agents. {exc}"
        ) from exc
    # `effective_value` is what a read returns; `value` is only for writing.
    value = secret.get("effective_value") if isinstance(secret, dict) else None
    token = value.strip() if isinstance(value, str) else ""
    if not re.fullmatch(r"[A-Za-z0-9_]+", token):
        raise SandboxHostError(f"{name} is empty or doesn't hold a GitHub token.")
    return token


def credential(operation):
    """Answer git, but only for https://github.com. git ends its request with a blank line."""
    if operation != "get":
        return  # nothing is stored, so there is nothing to store or erase
    request = {}
    for line in sys.stdin:
        if not line.strip():
            break
        key, _, value = line.rstrip("\n").partition("=")
        request[key] = value
    if (request.get("protocol"), request.get("host")) != ("https", "github.com"):
        return
    try:
        token = github_token()
    except SandboxHostError:
        print("quit=1")  # or git would go on to ask for a user name
        raise
    print(f"username=x-access-token\npassword={token}")


def gh(arguments):
    env = dict(os.environ)
    # The Host asks gh for its help at startup, which is no reason to fetch the token.
    if not {"--help", "--version"} & set(arguments):
        env["GH_TOKEN"] = github_token()
    os.execve(GH, ["gh", *arguments], env)


def main(argv=None):
    command, *arguments = sys.argv[1:] if argv is None else argv
    try:
        if command == "credential":
            credential(*arguments)
        elif command == "gh":
            gh(arguments)
        else:
            raise SandboxHostError(f"unknown command {command}")
    except SandboxHostError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
