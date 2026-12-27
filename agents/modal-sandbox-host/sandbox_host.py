"""Runs inside the Modal sandbox: `omni host`, signed in as sp-cloud-agents.

    sandbox_host.py run        the sandbox's main process
    sandbox_host.py token      print a Databricks token, for the ug wrapper
    sandbox_host.py status     is the Host online, and who owns it?
    sandbox_host.py session    create the standing Codex session and share it
    sandbox_host.py sessions   list the sessions on this Host
    sandbox_host.py delete-session ID

`run` takes its input from environment variables launch.py sets, and moves the
credential into a Databricks CLI profile. Omnigent doesn't pass DATABRICKS_*
credentials on to the sessions it starts, but it does pass the profile's name.
"""

import argparse
import configparser
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROFILE = "sp-cloud-agents"
SERVER_PATH = "/api/2.0/omnigent"
WORKSPACE = "/root/work"
EDITOR = 2  # Omnigent's levels: 1 read, 2 edit, 3 manage
UG_CONFIGURE_TIMEOUT_S = 300

# What a Local Host has in ~/.omnigent/config.yaml for Codex (agents/write_omnigent_config.py).
CODEX_APP_SERVER = {"command": "ug", "args": ["codex", "--skip-preflight"]}
CODEX_PROVIDER = {"kind": "cli-config", "cli": "codex", "model_provider": "Databricks", "default": True}


class SandboxHostError(Exception):
    pass


def write_private(path, text):
    """Write a file only this user can read, from its first byte."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)


def require_credential(name, value):
    """Refuse a value that would break the profile: parsers quote the broken line in their errors."""
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", value):
        raise SandboxHostError(f"{name} has characters no token or secret has. Store it again.")
    return value


def without_credentials(text):
    """Error text that is safe to log: a server's error can repeat what we sent it."""
    home = Path.home()
    profile = configparser.ConfigParser(interpolation=None)
    profile.read(home / ".databrickscfg")
    credentials = [profile.get(PROFILE, "client_secret", fallback="")]
    with contextlib.suppress(OSError):
        credentials.append((home / ".cloud-agent" / "modal-identity-token").read_text())
    for credential in filter(None, credentials):
        text = text.replace(credential, "***")
    return re.sub(r"(github_pat_|gh[pousr]_)[A-Za-z0-9_]+", r"\1***", text)


def write_profile(env, home):
    """Turn the sandbox's credential into a CLI profile; return the workspace URL and client ID."""
    missing = [
        name
        for name in ("DATABRICKS_HOST", "DATABRICKS_CLIENT_ID", "SANDBOX_HOST_ID", "SANDBOX_HOST_NAME")
        if not env.get(name)
    ]
    if missing:
        raise SandboxHostError(f"{', '.join(missing)} not set. Start the sandbox with launch.py.")
    host, client_id = env["DATABRICKS_HOST"].rstrip("/"), env["DATABRICKS_CLIENT_ID"]
    section = {"host": host, "client_id": client_id}

    sign_in = env.get("SANDBOX_SIGN_IN")
    if sign_in == "federation":
        if not env.get("MODAL_IDENTITY_TOKEN"):
            raise SandboxHostError("Modal gave this sandbox no identity token (MODAL_IDENTITY_TOKEN).")
        # Modal doesn't renew a sandbox's token, but it lasts 48 hours and a sandbox at most 24.
        token_file = home / ".cloud-agent" / "modal-identity-token"
        write_private(token_file, require_credential("MODAL_IDENTITY_TOKEN", env["MODAL_IDENTITY_TOKEN"]))
        section |= {
            "auth_type": "file-oidc",
            "oidc_token_filepath": str(token_file),  # databricks-sdk's name for it
            "databricks_id_token_filepath": str(token_file),  # the CLI's
        }
    elif sign_in == "secret":
        if not env.get("DATABRICKS_CLIENT_SECRET"):
            raise SandboxHostError("The Modal Secret has no DATABRICKS_CLIENT_SECRET.")
        secret = require_credential("DATABRICKS_CLIENT_SECRET", env["DATABRICKS_CLIENT_SECRET"])
        section |= {"auth_type": "oauth-m2m", "client_secret": secret}
    else:
        raise SandboxHostError(f"SANDBOX_SIGN_IN is {sign_in!r}, not federation or secret.")

    lines = [f"[{PROFILE}]", *(f"{key} = {value}" for key, value in section.items())]
    write_private(home / ".databrickscfg", "\n".join(lines) + "\n")
    return host, client_id


def github_secret_file(home):
    """Holds the name of the Unity Catalog secret with the GitHub token, never the token."""
    return home / ".cloud-agent" / "github-secret-name"


def write_omnigent_config(home, host, host_id, host_name):
    """The Host's fixed identity, the server, and Codex through ug."""
    config = {
        "host": {"host_id": host_id, "name": host_name},
        "server": f"{host}{SERVER_PATH}",
        "providers": {"Ixian Forge (ug)": CODEX_PROVIDER},
        "harness": {"codex-native": {"app_server": CODEX_APP_SERVER}},
    }
    # JSON is also YAML.
    write_private(home / ".omnigent" / "config.yaml", json.dumps(config, indent=2) + "\n")


def clean_environment(env):
    """The environment without credentials, so that only the profile can decide who we are."""
    kept = {
        key: value
        for key, value in env.items()
        if not key.startswith(("DATABRICKS_", "MODAL_IDENTITY_TOKEN", "OMNIGENT_HOST_", "SANDBOX_"))
    }
    return {**kept, "DATABRICKS_CONFIG_PROFILE": PROFILE}


def databricks(*args, body=None, timeout=None):
    """Run the Databricks CLI as the profile and return its JSON."""
    command = ["databricks", *args, "-p", PROFILE, "-o", "json"]
    if body is not None:
        command += ["--json", json.dumps(body)]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, env=clean_environment(os.environ), timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise SandboxHostError(f"databricks {' '.join(args[:2])} took over {timeout} s.") from None
    if result.returncode != 0:
        raise SandboxHostError(f"databricks {' '.join(args[:2])} failed: {without_credentials(result.stderr.strip())}")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise SandboxHostError(f"databricks {' '.join(args[:2])} didn't answer with JSON.") from exc


def require_service_principal(client_id):
    """Refuse to go on as anyone but the service principal, above all the Operator."""
    # A service principal's user name is its application ID.
    if databricks("current-user", "me").get("userName") != client_id:
        raise SandboxHostError("signed in, but not as the service principal asked for. Not starting the Host.")


def configure_codex(env):
    """Point Codex at the Unity Gateway; return whether it worked."""
    try:
        result = subprocess.run(
            ["ug", "configure", "--agents", "codex", "--profile", PROFILE],
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=UG_CONFIGURE_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"ug configure didn't finish: {type(exc).__name__}", file=sys.stderr)
        return False
    return result.returncode == 0


def run():
    home = Path.home()
    host, client_id = write_profile(os.environ, home)
    write_omnigent_config(home, host, os.environ["SANDBOX_HOST_ID"], os.environ["SANDBOX_HOST_NAME"])
    # A file, because Omnigent strips unknown variables from the sessions it starts. The
    # secret is first read when git or gh needs it, so a missing one doesn't stop the Host.
    if os.environ.get("SANDBOX_GITHUB_SECRET"):
        write_private(github_secret_file(home), os.environ["SANDBOX_GITHUB_SECRET"] + "\n")
    env = clean_environment(os.environ)
    require_service_principal(client_id)
    print("Signed in to Databricks as the service principal.", flush=True)
    Path(WORKSPACE).mkdir(parents=True, exist_ok=True)
    if not configure_codex(env):
        # The Host's ownership can be checked without any model, so carry on.
        print(
            "warning: `ug configure` failed, so Codex sessions won't work. "
            "Are the model grants from #10 applied?",
            file=sys.stderr,
            flush=True,
        )
    command = ["omni", "host", "--server", f"{host}{SERVER_PATH}", "--no-open", "--non-interactive"]
    os.execvpe(command[0], command, env)


def token():
    env = clean_environment(os.environ)
    os.environ.clear()
    os.environ.update(env)
    from databricks.sdk.config import Config

    try:
        header = Config(profile=PROFILE).authenticate()["Authorization"]
    except Exception as exc:
        # `ug configure` repeats this in the sandbox's log.
        raise SandboxHostError(f"no Databricks token: {without_credentials(str(exc))}") from None
    print(header.removeprefix("Bearer "))


def read_setup(home):
    """The server URL and Host ID that `run` wrote."""
    import yaml  # Omnigent may rewrite the file, and not as JSON

    try:
        config = yaml.safe_load((home / ".omnigent" / "config.yaml").read_text())
        return config["server"], config["host"]["host_id"]
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise SandboxHostError("the Host isn't set up yet. Check its logs.") from exc


def client_id_of_profile(home):
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(home / ".databrickscfg")
    return parser[PROFILE]["client_id"]


def host_status():
    """Raise unless the Host is online and owned by the service principal."""
    _, host_id = read_setup(Path.home())
    require_service_principal(client_id_of_profile(Path.home()))
    me = databricks("api", "get", f"{SERVER_PATH}/v1/me").get("user_id")
    # Omnigent answers 403 here for anyone but the owner.
    found = databricks("api", "get", f"{SERVER_PATH}/v1/hosts/{host_id}")
    if not me or found.get("owner") != me:
        raise SandboxHostError("the Host's owner isn't sp-cloud-agents.")
    if found.get("status") != "online":
        raise SandboxHostError(f"the Host is {found.get('status')}. Its owner is sp-cloud-agents.")
    return host_id


def status():
    host_status()
    print("Host online. Owner: sp-cloud-agents.")


def session_record():
    return Path.home() / ".cloud-agent" / "session-id"


@contextlib.contextmanager
def session_lock():
    """Let one command at a time create or delete sessions."""
    session_record().parent.mkdir(parents=True, exist_ok=True)
    with open(session_record().with_name("session.lock"), "w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SandboxHostError("another session command is running. Try again when it's done.") from exc
        yield


def session(operator, title, model):
    """Create the standing session once, then make sure the Operator can edit it."""
    host_id = host_status()
    server, _ = read_setup(Path.home())
    record = session_record()
    if record.exists():
        session_id = record.read_text().strip()
        print(f"Using the session created earlier: {session_id}")
    else:
        command = ["omni", "session", "create", "--agent", "codex", "--host-id", host_id]
        command += ["--workspace", WORKSPACE, "--title", title, "--server", server, "--json"]
        if model:
            command += ["--model", model]
        result = subprocess.run(command, capture_output=True, text=True, env=clean_environment(os.environ))
        try:
            if result.returncode != 0:
                raise ValueError(without_credentials(result.stderr.strip()))
            session_id = json.loads(result.stdout)["session_id"]
        except (ValueError, KeyError) as exc:
            raise SandboxHostError(
                f"omni session create failed: {exc}\n"
                "It may still have created a session. Look with `launch.py sessions` before trying again."
            ) from exc
        write_private(record, session_id + "\n")
        print(f"Created session {session_id}")

    # Omnigent 0.27.0 has no CLI command for sharing. This is the documented REST call
    # behind the Share button (openapi.json in the omnigent repo). Without
    # `ensure_minimum` it also lowers a stronger grant to an editor's.
    path = f"{SERVER_PATH}/v1/sessions/{session_id}/permissions"
    grant = databricks("api", "put", path, body={"user_id": operator, "level": EDITOR})
    if grant.get("user_id") != operator or grant.get("level") != EDITOR:
        raise SandboxHostError("the server didn't make the Operator exactly an editor of the session.")
    print("Shared with the Operator as an editor.")


def sessions():
    """List this Host's sessions. A replacement sandbox has the same Host ID, so it sees the old ones."""
    _, host_id = read_setup(Path.home())
    query = "visibility=mine&include_archived=true&limit=1000"
    found = databricks("api", "get", f"{SERVER_PATH}/v1/sessions?{query}")["data"]
    mine = [each for each in found if each.get("host_id") == host_id]
    for each in mine:
        print(f"{each['id']}  {each.get('title') or '(no title)'}")
    if not mine:
        print("No sessions on this Host.")


def delete_session(session_id):
    """Delete a session and its chat history. Only its owner can, so not the Operator."""
    if not re.fullmatch(r"\w+", session_id):
        raise SandboxHostError("that isn't a session ID. List them with `launch.py sessions`.")
    # Omnigent 0.27.0 has no CLI command for this either; also in openapi.json.
    answer = databricks("api", "delete", f"{SERVER_PATH}/v1/sessions/{session_id}")
    if answer.get("deleted") is not True:
        raise SandboxHostError("the server didn't confirm that it deleted the session.")
    record = session_record()
    if record.exists() and record.read_text().strip() == session_id:
        record.unlink()
    print(f"Deleted session {session_id}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "token", "status", "sessions"):
        commands.add_parser(name)
    create = commands.add_parser("session")
    create.add_argument("--operator", required=True)
    create.add_argument("--title", required=True)
    create.add_argument("--model")
    commands.add_parser("delete-session").add_argument("session_id")
    args = parser.parse_args(argv)
    try:
        if args.command == "session":
            with session_lock():
                session(args.operator, args.title, args.model)
        elif args.command == "delete-session":
            with session_lock():
                delete_session(args.session_id)
        else:
            {"run": run, "token": token, "status": status, "sessions": sessions}[args.command]()
    except SandboxHostError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
