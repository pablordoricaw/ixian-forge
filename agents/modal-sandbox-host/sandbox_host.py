"""Runs inside the Modal sandbox: `omni host`, signed in as sp-cloud-agents.

    sandbox_host.py run        the sandbox's main process
    sandbox_host.py token      print a Databricks token, for the ug wrapper
    sandbox_host.py status     is the Host online, and who owns it?
    sandbox_host.py session    share the standing Codex session, creating it if there is none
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
from urllib.parse import urlencode

PROFILE = "sp-cloud-agents"
TASK = "mise run agents:sandbox:"  # on the Operator's machine
SERVER_PATH = "/api/2.0/omnigent"
WORKSPACE = "/root/work"
EDITOR = 2  # Omnigent's levels: 1 read, 2 edit, 3 manage
UG_CONFIGURE_TIMEOUT_S = 300
PAGE_SIZE = 1000  # the most Omnigent 0.27.0 allows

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


def require_secret(value):
    """Refuse a value that would break the profile: parsers quote the broken line in their errors."""
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", value):
        raise SandboxHostError(f"DATABRICKS_CLIENT_SECRET has characters no secret has. Renew it: {TASK}secret")
    return value


def without_credentials(text):
    """Error text that is safe to log: a server's error can repeat what we sent it."""
    profile = configparser.ConfigParser(interpolation=None)
    profile.read(Path.home() / ".databrickscfg")
    if secret := profile.get(PROFILE, "client_secret", fallback=""):
        text = text.replace(secret, "***")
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
    if not env.get("DATABRICKS_CLIENT_SECRET"):
        raise SandboxHostError("The Modal Secret has no DATABRICKS_CLIENT_SECRET.")
    host, client_id = env["DATABRICKS_HOST"].rstrip("/"), env["DATABRICKS_CLIENT_ID"]
    section = {
        "host": host,
        "client_id": client_id,
        "auth_type": "oauth-m2m",
        "client_secret": require_secret(env["DATABRICKS_CLIENT_SECRET"]),
    }
    lines = [f"[{PROFILE}]", *(f"{key} = {value}" for key, value in section.items())]
    write_private(home / ".databrickscfg", "\n".join(lines) + "\n")
    return host, client_id


def github_secret_file(home):
    """Holds the name of the Unity Catalog secret with the GitHub token, never the token."""
    return home / ".cloud-agent" / "github-secret-name"


def host_log():
    """The log of this sandbox's own `omni host`, next to those of any other one started here."""
    return Path.home() / ".omnigent" / "logs" / "host" / "host-modal-sandbox.log"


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
        key: value for key, value in env.items() if not key.startswith(("DATABRICKS_", "OMNIGENT_HOST_", "SANDBOX_"))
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
            "Are the model grants applied (infra/README.md)?",
            file=sys.stderr,
            flush=True,
        )
    # Omnigent 0.27.0 appends to the file this names. The sessions don't inherit it: each
    # runner gets a log of its own (host/connect.py), so only this process writes here.
    write_private(host_log(), "")
    env = {**env, "OMNIGENT_PROCESS_LOG_FILE": str(host_log())}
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


def connection():
    """Which of its connections to the server this sandbox's `omni host` has open now, as a number.

    The server doesn't say which sandbox a Host is on, and for up to 90 s it can call the
    Host of a replaced one online. So this reads the log that run() gave this sandbox's own
    `omni host`, and no other: the agent can start another one here. Omnigent 0.27.0
    (host/connect.py, _connect_and_serve) logs "Host tunnel connected" when the server has
    accepted a connection, and "Host tunnel disconnected" when that ends, for each
    reconnection too.
    """
    text = host_log().read_text(errors="replace") if host_log().exists() else ""
    events = re.findall(r"\| Host tunnel (connected|disconnected)\b", text)
    if not events or events[-1] != "connected":
        raise SandboxHostError("this sandbox's Host isn't connected to the server.")
    return events.count("connected")


def host_status():
    """Raise unless this sandbox's Host is online and owned by the service principal."""
    _, host_id = read_setup(Path.home())
    connected = connection()
    require_service_principal(client_id_of_profile(Path.home()))
    me = databricks("api", "get", f"{SERVER_PATH}/v1/me").get("user_id")
    # Omnigent answers 403 here for anyone but the owner.
    found = databricks("api", "get", f"{SERVER_PATH}/v1/hosts/{host_id}")
    if not me or found.get("owner") != me:
        raise SandboxHostError("the Host's owner isn't sp-cloud-agents.")
    if found.get("status") != "online":
        raise SandboxHostError(f"the Host is {found.get('status')}. Its owner is sp-cloud-agents.")
    # The server can accept a connection and still refuse the Host a moment later.
    if connection() != connected:
        raise SandboxHostError("this sandbox's Host is reconnecting to the server.")
    return host_id


def status():
    host_status()
    print("Host online. Owner: sp-cloud-agents.")


@contextlib.contextmanager
def session_lock():
    """Let one command at a time create or delete sessions, so that two can't both create one."""
    path = Path.home() / ".cloud-agent" / "session.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SandboxHostError("another session command is running. Try again when it's done.") from exc
        yield


def host_sessions(host_id):
    """Every session on this Host, archived and sub-agents' ones too.

    The server can't filter by Host, so this reads all of sp-cloud-agents' sessions, page
    by page. A replacement sandbox has the same Host ID, so it sees the old sessions.
    """
    query = {"visibility": "mine", "kind": "any", "include_archived": "true", "limit": PAGE_SIZE}
    found, cursors = [], set()
    while True:
        page = databricks("api", "get", f"{SERVER_PATH}/v1/sessions?{urlencode(query)}")
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise SandboxHostError("the server's answer isn't a list of sessions.")
        found += [each for each in page["data"] if each.get("host_id") == host_id]
        if not page.get("has_more"):
            return found
        cursor = page.get("last_id")
        # Part of the list won't do: `session` could take a missing session for none, and create another.
        if not cursor or cursor in cursors:
            raise SandboxHostError("the server didn't give the next page of sessions, so the list isn't complete.")
        cursors.add(cursor)
        query["after"] = cursor


def session_line(each):
    notes = [note for note, key in (("archived", "archived"), ("sub-agent", "parent_session_id")) if each.get(key)]
    line = f"{each['id']}  {each.get('title') or '(no title)'}"
    return f"{line} ({', '.join(notes)})" if notes else line


def create_session(host_id, title, model):
    server, _ = read_setup(Path.home())
    command = ["omni", "session", "create", "--agent", "codex", "--host-id", host_id]
    command += ["--workspace", WORKSPACE, "--title", title, "--server", server, "--json"]
    if model:
        command += ["--model", model]
    result = subprocess.run(command, capture_output=True, text=True, env=clean_environment(os.environ))
    try:
        if result.returncode != 0:
            raise ValueError(without_credentials(result.stderr.strip()))
        return json.loads(result.stdout)["session_id"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SandboxHostError(
            f"omni session create failed: {exc}\n"
            "If the server created the session after all, running this again uses it."
        ) from exc


def session(operator, title, model, chosen):
    """Find the standing session, or create it, and make sure the Operator can edit it."""
    host_id = host_status()
    # The server knows the session after a replacement or an interrupted create; this disk doesn't.
    standing = [
        each for each in host_sessions(host_id) if not each.get("archived") and not each.get("parent_session_id")
    ]
    if chosen:
        if chosen not in [each["id"] for each in standing]:
            raise SandboxHostError(f"{chosen} isn't an active session on this Host. List them: {TASK}sessions")
        session_id = chosen
    elif len(standing) > 1:
        raise SandboxHostError(
            "this Host has several sessions:\n"
            + "\n".join(session_line(each) for each in standing)
            + f"\nChoose one with `{TASK}session -- --id <session ID>`, "
            f"or delete the others with `{TASK}delete-session -- <session ID>`."
        )
    elif standing:
        session_id = standing[0]["id"]
    else:
        session_id = None

    if session_id:
        print(f"Using the session {session_id}")
    else:
        session_id = create_session(host_id, title, model)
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
    """List this Host's sessions."""
    _, host_id = read_setup(Path.home())
    found = host_sessions(host_id)
    for each in found:
        print(session_line(each))
    if not found:
        print("No sessions on this Host.")


def delete_session(session_id):
    """Delete a session and its chat history. Only its owner can, so not the Operator."""
    if not re.fullmatch(r"\w+", session_id):
        raise SandboxHostError(f"that isn't a session ID. List them: {TASK}sessions")
    # Omnigent 0.27.0 has no CLI command for this either; also in openapi.json.
    answer = databricks("api", "delete", f"{SERVER_PATH}/v1/sessions/{session_id}")
    if answer.get("deleted") is not True:
        raise SandboxHostError("the server didn't confirm that it deleted the session.")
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
    create.add_argument("--id")
    commands.add_parser("delete-session").add_argument("session_id")
    args = parser.parse_args(argv)
    try:
        if args.command == "session":
            with session_lock():
                session(args.operator, args.title, args.model, args.id)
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
