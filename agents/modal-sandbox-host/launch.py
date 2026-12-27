# /// script
# requires-python = ">=3.12"
# dependencies = ["modal==1.7.1"]
# ///
"""Run a Modal sandbox as a Sandbox Host owned by sp-cloud-agents.

Each command is also a Mise task, `mise run agents:sandbox:<command>`:

    secret                 renew the sandbox's sign-in secret, in Databricks and Modal
    launch                 start the sandbox, unless it runs already, and wait for the Host
    status                 sandbox state, and the Host's owner
    logs                   the Host's recent output
    session                the standing Codex session, shared with the Operator
    sessions               the Host's sessions
    delete-session ID      delete one, with its chat history
    stop                   stop the sandbox

The workspace URL, the service principal and the Operator's address come from
the Databricks CLI profiles, so none is committed. Those profiles are used only
on this machine: nothing of the Operator's goes into the sandbox.
"""

import argparse
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = "ixian-forge"
NAME = "modal-sandbox-host"
ALREADY_RUNNING = f"{NAME} is already running. Stop it first to change its settings."
SERVICE_PRINCIPAL = "sp-cloud-agents"
SECRET = "sp-cloud-agents-oauth"
SECRET_KEY = "DATABRICKS_CLIENT_SECRET"
GITHUB_SECRET = "adb_ixian_forge.agent_secrets.github_credential"
TASK = "mise run agents:sandbox:"

DEFAULT_HOURS = 4
MAX_HOURS = 24  # Modal's limit
SECRET_MARGIN_HOURS = 1  # the sign-in secret outlives the sandbox by this much
CLOCK_MARGIN = timedelta(minutes=5)  # so a fast clock here never makes an active secret look expired
CPU = 2.0
MEMORY_MIB = 4096
ONLINE_TIMEOUT_S = 600  # `ug configure` alone may take 300 s
POLL_S = 10
CHECK_TIMEOUT_S = 60
ANSWER_POLL_S = 0.5
CHECK_THREAD = "host-check"
IN_SANDBOX = ["/opt/venv/bin/python", "/opt/cloud-agent/sandbox_host.py"]

INTERRUPTED = {
    "launch": "The sandbox may be running, and costing money. "
    f"Check it with `{TASK}status`, or stop it with `{TASK}stop`.",
    "secret": "Databricks may have a new secret that nothing uses. It expires by itself.",
    "session": "It may still be running in the sandbox. Running it again is safe.",
}


class LaunchError(Exception):
    pass


def run_databricks(profile, *args):
    """Run a Databricks CLI command as the Operator. Its output may hold a secret, so show it with care."""
    command = ["databricks", *args, "-p", profile, "-o", "json"]
    try:
        # With "replace", output that isn't UTF-8 raises no error, which would carry the output.
        return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        problem = "the Databricks CLI isn't installed."
    except OSError as exc:
        problem = f"couldn't run the Databricks CLI ({type(exc).__name__})."
    raise LaunchError(problem)


def databricks(profile, *args):
    """Run a read-only command and return its JSON. Its errors show stderr, so never create a secret with it."""
    result = run_databricks(profile, *args)
    try:
        answer = json.loads(result.stdout)
    except ValueError:
        answer = None
    if result.returncode != 0 or answer is None:
        # The account profile signs in through the Azure CLI (infra/README.md).
        sign_in = "az login" if args[0] == "account" else f"databricks auth login --profile {profile}"
        raise LaunchError(
            f"`databricks {' '.join(args[:2])}` failed for the CLI profile {profile}. "
            f"Sign in with `{sign_in}`. {result.stderr.strip()}".rstrip()
        )
    return answer


def workspace_host(profile):
    host = (databricks(profile, "auth", "describe").get("details") or {}).get("host")
    if not host:
        raise LaunchError(f"no workspace URL in the CLI profile {profile}.")
    return host.rstrip("/")


def service_principal(profile, field, *scope):
    """One field of sp-cloud-agents, as the workspace or (scope "account") the account knows it."""
    command = [*scope, "service-principals", "list", "--filter", f'displayName eq "{SERVICE_PRINCIPAL}"']
    found = databricks(profile, *command)
    if len(found) != 1 or not found[0].get(field):
        raise LaunchError(f"found {len(found)} service principals named {SERVICE_PRINCIPAL}, expected one.")
    return found[0][field]


def host_id(host):
    """The same Host ID on every launch, so a replacement sandbox is the same Host."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{host}/{APP}/{NAME}").hex


def running_sandbox(modal):
    try:
        return modal.Sandbox.from_name(APP, NAME)
    except modal.exception.NotFoundError:
        return None


def require_running(modal):
    sandbox = running_sandbox(modal)
    if sandbox is None:
        raise LaunchError(f"the sandbox isn't running. Start it with `{TASK}launch`.")
    return sandbox


def is_expired(secret):
    try:
        expires = datetime.fromisoformat(secret["expire_time"])
    except (KeyError, TypeError, ValueError):
        return False  # it has no end, or none we can read
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires < datetime.now(timezone.utc) - CLOCK_MARGIN


def delete_databricks_secret(profile, principal, secret_id):
    command = ["account", "service-principal-secrets", "delete", principal, secret_id]
    return run_databricks(profile, *command).returncode == 0


def delete_expired_secrets(profile, principal):
    """Delete only expired ones, as a running sandbox may use any other; return how many are left."""
    found = databricks(profile, "account", "service-principal-secrets", "list", principal)
    expired = [each["id"] for each in found if is_expired(each) and each.get("id")]
    deleted = sum(delete_databricks_secret(profile, principal, each) for each in expired)
    if deleted:
        print(f"Deleted {deleted} expired Databricks secret(s) of {SERVICE_PRINCIPAL}.")
    if deleted < len(expired):
        print(f"warning: couldn't delete {len(expired) - deleted} expired Databricks secret(s).", file=sys.stderr)
    return len(found) - deleted


def undo_databricks_secret(profile, principal, secret_id, lifetime_hours):
    """Delete the secret just created, and say how that went. It never raises, not even on Ctrl-C."""
    try:
        deleted = delete_databricks_secret(profile, principal, secret_id)
    except BaseException:
        deleted = False
    if deleted:
        return "The new Databricks secret was deleted again."
    return (
        "The new Databricks secret couldn't be deleted. Nothing uses it, and it expires "
        f"in {lifetime_hours} h. To delete it sooner, see `databricks account service-principal-secrets`."
    )


def create_databricks_secret(profile, principal, lifetime_hours, others):
    """Return the new secret's ID and value. No error may show the command's output: it can hold the value."""
    lifetime = f"{lifetime_hours * 60 * 60}s"
    command = ["account", "service-principal-secrets", "create", principal, "--lifetime", lifetime]
    result = run_databricks(profile, *command)
    try:
        answer = json.loads(result.stdout)
    except ValueError:
        answer = None
    answer = answer if isinstance(answer, dict) else {}
    secret_id, value = answer.get("id"), answer.get("secret")
    has_id = isinstance(secret_id, str) and re.fullmatch(r"\w[\w-]*", secret_id) and secret_id != value
    if result.returncode == 0 and has_id and isinstance(value, str) and value:
        return secret_id, value

    if has_id:
        outcome = undo_databricks_secret(profile, principal, secret_id, lifetime_hours)
    else:
        outcome = f"If it made a secret after all, nothing uses it, and it expires in {lifetime_hours} h."
    raise LaunchError(
        f"creating the Databricks secret failed (exit code {result.returncode}). Its output isn't shown, "
        f"because it can hold the secret. {SERVICE_PRINCIPAL} has {others} other secret(s), and Databricks "
        f"allows five. The Modal Secret hasn't changed. {outcome}"
    )


def secret(modal, args):
    # First, so that a Modal sign-in that doesn't work stops us before there is a new secret.
    stored = modal.Secret.from_name(args.secret_name)
    try:
        stored.hydrate()
    except modal.exception.NotFoundError:
        stored = None

    lifetime_hours = args.hours + SECRET_MARGIN_HOURS
    principal = service_principal(args.profile, "id", "account")
    others = delete_expired_secrets(args.profile, principal)
    secret_id, value = create_databricks_secret(args.profile, principal, lifetime_hours, others)
    failure = None
    try:
        if stored is None:
            modal.Secret.objects.create(args.secret_name, {SECRET_KEY: value})
        else:
            stored.update({SECRET_KEY: value})  # in place, so there is always one
    except BaseException as exc:  # Ctrl-C too: the new secret must not stay behind
        # Only the error's type: its text could repeat what we sent. And undo it below, not
        # here, or an error there would be printed together with this one.
        failure = type(exc).__name__
    if failure:
        outcome = undo_databricks_secret(args.profile, principal, secret_id, lifetime_hours)
        raise LaunchError(
            f"storing the secret in Modal failed ({failure}). {outcome} Run this again before "
            f"the next launch: the Modal Secret {args.secret_name} may be missing or no longer work."
        )
    print(
        f"The Modal Secret {args.secret_name} has a new sign-in secret, which expires in {lifetime_hours} h. "
        f"Launch now, for at most {args.hours} h."
    )


def describe(state):
    if not state.termination_reason_name:
        return state.state_name
    return f"{state.state_name} ({state.termination_reason_name}, exit code {state.exit_code})"


def check_host(modal, sandbox):
    """Return None if the Host is online and sp-cloud-agents owns it, or else why not."""
    try:
        state = sandbox.status()
        if state.termination_reason_name:
            raise LaunchError(f"the sandbox stopped before the Host was online: {describe(state)}. See `{TASK}logs`.")
        if not state.is_running:
            return f"the sandbox is {state.state_name}"
        code, _, errors = execute(sandbox, "status", timeout=CHECK_TIMEOUT_S)
    except modal.exception.AuthError:
        raise
    except (modal.exception.Error, OSError) as exc:
        return f"the check failed: {type(exc).__name__}"  # the next one may work
    return None if code == 0 else " ".join(errors.split()) or f"the check failed with exit code {code}"


def now():
    """Seconds on a clock that also counts while the laptop sleeps, as the sandbox costs money then too."""
    # Linux needs CLOCK_BOOTTIME for that. macOS doesn't have it, but there CLOCK_MONOTONIC does it.
    return time.clock_gettime(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))


def check_within(seconds, modal, sandbox):
    """check_host, but give up on it after some seconds: Modal's calls can hang.

    A call can't be stopped, so it stays behind in a daemon thread. run() doesn't wait for it.
    """
    deadline = now() + seconds
    answers = queue.SimpleQueue()

    def check():
        try:
            answers.put((check_host(modal, sandbox), None))
        except BaseException as exc:
            answers.put((None, exc))

    threading.Thread(target=check, name=CHECK_THREAD, daemon=True).start()
    while (left := deadline - now()) > 0:
        # In short waits: a Ctrl-C just before one starts is only noticed when it ends.
        try:
            reason, error = answers.get(timeout=min(left, ANSWER_POLL_S))
        except queue.Empty:
            continue
        if error:
            raise error
        return reason
    return f"Modal didn't answer the check within {seconds:.0f} s"


def wait_until_online(modal, sandbox):
    """Return once a check has found the Host online and the time isn't up. Later doesn't count."""
    start = now()
    reason = None
    while (waited := now() - start) < ONLINE_TIMEOUT_S:
        left = ONLINE_TIMEOUT_S - waited
        reason = check_within(min(left, CHECK_TIMEOUT_S), modal, sandbox)
        waited = now() - start  # again: this process may have been held up, too
        if reason is None:
            if waited < ONLINE_TIMEOUT_S:
                print(f"Host online. Owner: {SERVICE_PRINCIPAL}.")
                return
            reason = f"it was found online only after {waited:.0f} s. Launch again to check"
        print(f"Waiting for the Host, {waited:.0f} s: {reason}", flush=True)
        time.sleep(min(POLL_S, max(0, ONLINE_TIMEOUT_S - waited)))
    raise LaunchError(
        f"the Host wasn't online within {ONLINE_TIMEOUT_S} s: {reason}\n"
        "As far as we know, the sandbox is still running, and costing money. "
        f"See `{TASK}logs`, or stop it with `{TASK}stop`."
    )


def launch(modal, args):
    sandbox = running_sandbox(modal)
    if sandbox is None:
        sandbox = start_sandbox(modal, args)
    else:
        print(ALREADY_RUNNING)
    wait_until_online(modal, sandbox)


def start_sandbox(modal, args):
    host = workspace_host(args.profile)
    env = {
        "DATABRICKS_HOST": host,
        "DATABRICKS_CLIENT_ID": service_principal(args.profile, "applicationId"),
        "SANDBOX_HOST_ID": host_id(host),
        "SANDBOX_HOST_NAME": NAME,
        "SANDBOX_GITHUB_SECRET": args.github_secret,
    }
    sign_in = modal.Secret.from_name(args.secret_name, required_keys=[SECRET_KEY])
    try:
        sign_in.hydrate()
    except (modal.exception.NotFoundError, modal.exception.InvalidError) as exc:
        raise LaunchError(
            f"no Modal Secret {args.secret_name} with a {SECRET_KEY}. Create it with `{TASK}secret`."
        ) from exc

    app = modal.App.lookup(APP, create_if_missing=True)
    print("Building the image if it changed. The first time takes some minutes.")
    try:
        with modal.enable_output():
            sandbox = modal.Sandbox.create(
                *IN_SANDBOX,
                "run",
                app=app,
                name=NAME,  # unique among running sandboxes: a second launch can't start another
                tags={"project": "ixian-forge"},
                image=modal.Image.from_dockerfile(HERE / "Dockerfile", context_dir=HERE),
                env=env,
                secrets=[sign_in],
                timeout=args.hours * 60 * 60,
                # The request is also the limit, so the cost can't burst past it.
                cpu=(CPU, CPU),
                memory=(MEMORY_MIB, MEMORY_MIB),
            )
    except modal.exception.AlreadyExistsError:
        print(ALREADY_RUNNING)
        return require_running(modal)
    print(f"Started {NAME} for at most {args.hours} h.")
    return sandbox


def execute(sandbox, *args, timeout=None):
    """Run sandbox_host.py in the sandbox; return its exit code, output and errors."""
    process = sandbox.exec(*IN_SANDBOX, *args, timeout=timeout)
    output, errors = process.stdout.read(), process.stderr.read()
    return process.wait(), output, errors.strip().removeprefix("error: ")


def run_in_sandbox(sandbox, *args):
    code, output, errors = execute(sandbox, *args)
    print(output, end="")
    if code != 0:
        raise LaunchError(errors or f"exit code {code} in the sandbox")


def status(modal, args):
    try:
        sandbox = modal.Sandbox.from_name(APP, NAME, include_terminated=True)
    except modal.exception.NotFoundError:
        print(f"{NAME} has never run.")
        return
    state = sandbox.status()
    print(f"Sandbox: {describe(state)}, since {state.since:%Y-%m-%d %H:%M} UTC")
    if state.is_running:
        run_in_sandbox(sandbox, "status")


def logs(modal, args):
    try:
        sandbox = modal.Sandbox.from_name(APP, NAME, include_terminated=True)
    except modal.exception.NotFoundError as exc:
        raise LaunchError(f"{NAME} has never run.") from exc
    for entry in sandbox.logs.tail(args.lines):
        print(entry.message, end="")


def session(modal, args):
    sandbox = require_running(modal)
    # The ID Omnigent knows the Operator by, exactly as the server spells it.
    operator = databricks(args.profile, "api", "get", "/api/2.0/omnigent/v1/me").get("user_id")
    if not operator:
        raise LaunchError("Omnigent didn't say who the Operator is.")
    options = ["--model", args.model] if args.model else []
    options += ["--id", args.id] if args.id else []
    run_in_sandbox(sandbox, "session", "--operator", operator, "--title", args.title, *options)


def sessions(modal, args):
    run_in_sandbox(require_running(modal), "sessions")


def delete_session(modal, args):
    run_in_sandbox(require_running(modal), "delete-session", args.session_id)


def stop(modal, args):
    sandbox = running_sandbox(modal)
    if sandbox is None:
        print(f"{NAME} isn't running.")
        return
    sandbox.terminate(wait=True)
    print(f"Stopped {NAME}.")


def hours(text):
    value = int(text)
    if not 1 <= value <= MAX_HOURS:
        raise argparse.ArgumentTypeError(f"must be 1 to {MAX_HOURS}, Modal's limit")
    return value


def secret_name(text):
    if not re.fullmatch(r"[\w-]+(\.[\w-]+){2}", text):
        raise argparse.ArgumentTypeError("must be a full name: <catalog>.<schema>.<secret>")
    return text


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # On each command, not before it: Mise adds its arguments at the end.
    workspace = argparse.ArgumentParser(add_help=False)
    workspace.add_argument("--profile", default="adb-ixian-forge", help="the Operator's Databricks CLI profile")
    sign_in = argparse.ArgumentParser(add_help=False)
    sign_in.add_argument("--secret-name", default=SECRET, help="the Modal Secret with the sign-in secret")

    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in (("status", status), ("sessions", sessions), ("stop", stop)):
        commands.add_parser(name).set_defaults(function=function)

    renew = commands.add_parser("secret", parents=[sign_in])
    renew.add_argument(
        "--hours",
        type=hours,
        default=DEFAULT_HOURS,
        help=f"the --hours of the next launch; the secret lasts an hour more (default {DEFAULT_HOURS})",
    )
    renew.add_argument(
        "--profile", default="adb-pablordoricaw-account", help="the Operator's Databricks CLI profile for the account"
    )
    renew.set_defaults(function=secret)

    start = commands.add_parser("launch", parents=[workspace, sign_in])
    start.add_argument(
        "--hours",
        type=hours,
        default=DEFAULT_HOURS,
        help=f"the sandbox's lifetime (default {DEFAULT_HOURS}, at most {MAX_HOURS})",
    )
    start.add_argument(
        "--github-secret",
        type=secret_name,
        default=GITHUB_SECRET,
        help="the Unity Catalog secret with the agent's GitHub token (its name, never the token)",
    )
    start.set_defaults(function=launch)

    show = commands.add_parser("logs")
    show.add_argument("--lines", type=int, default=100)
    show.set_defaults(function=logs)

    create = commands.add_parser("session", parents=[workspace])
    create.add_argument("--id", help="which session to share, if the Host has several")
    create.add_argument("--title", default="Cloud Agent (Modal)", help="only for a new session")
    create.add_argument(
        "--model", help="only for a new session: a model service; by default the Coding Agent Configuration's"
    )
    create.set_defaults(function=session)

    delete = commands.add_parser("delete-session")
    delete.add_argument("session_id")
    delete.set_defaults(function=delete_session)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    try:
        import modal
    except ImportError:
        print("error: the Modal SDK is missing. Start this script with `uv run`.", file=sys.stderr)
        return 1
    try:
        args.function(modal, args)
    except LaunchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except modal.exception.AuthError as exc:
        print(f"error: not signed in to Modal. Run `uvx modal token new`. {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"\nInterrupted. {INTERRUPTED.get(args.command, '')}".rstrip(), file=sys.stderr)
        return 130
    return 0


def run():
    """main(), as a process that ends even if a check still hangs."""
    code = main()
    if any(thread.name == CHECK_THREAD for thread in threading.enumerate()):
        # Modal waits for its own calls when Python exits, so don't exit that way.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    sys.exit(code)


if __name__ == "__main__":
    run()
