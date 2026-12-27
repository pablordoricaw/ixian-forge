# /// script
# requires-python = ">=3.12"
# dependencies = ["modal==1.7.1"]
# ///
"""Run a Modal sandbox as a Sandbox Host owned by sp-cloud-agents (spike, #20).

    uv run spikes/modal-sandbox-host/launch.py policy        print the federation policy to create
    uv run spikes/modal-sandbox-host/launch.py launch        start the sandbox, unless it runs already
    uv run spikes/modal-sandbox-host/launch.py status        sandbox state, and the Host's owner
    uv run spikes/modal-sandbox-host/launch.py logs          the Host's recent output
    uv run spikes/modal-sandbox-host/launch.py session       a Codex session shared with the Operator
    uv run spikes/modal-sandbox-host/launch.py sessions      the Host's sessions
    uv run spikes/modal-sandbox-host/launch.py delete-session ID    delete one, with its chat history
    uv run spikes/modal-sandbox-host/launch.py stop          stop the sandbox
    ... | uv run spikes/modal-sandbox-host/launch.py store-secret    fallback sign-in only

The workspace URL, the service principal and the Operator's address come from
the Databricks CLI profile, so none is committed. That profile is used only on
this machine: nothing of the Operator's goes into the sandbox.
"""

import argparse
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Modal puts the App in the identity token only if its name is letters, digits, dashes, periods and underscores.
APP = "ixian-forge-spike-20"
NAME = "modal-sandbox-host"
SERVICE_PRINCIPAL = "sp-cloud-agents"
SECRET = "sp-cloud-agents-oauth"
SECRET_KEY = "DATABRICKS_CLIENT_SECRET"
GITHUB_SECRET = "adb_ixian_forge.agent_secrets.gh-pat-test"

MAX_HOURS = 24  # Modal's limit
CPU = 2.0
MEMORY_MIB = 4096
IN_SANDBOX = ["/opt/venv/bin/python", "/opt/cloud-agent/sandbox_host.py"]


class LaunchError(Exception):
    pass


def databricks(profile, *args):
    """Run a read-only Databricks CLI command as the Operator and return its JSON."""
    try:
        result = subprocess.run(
            ["databricks", *args, "-p", profile, "-o", "json"], capture_output=True, text=True
        )
    except FileNotFoundError as exc:
        raise LaunchError("the Databricks CLI isn't installed.") from exc
    try:
        answer = json.loads(result.stdout)
    except ValueError:
        answer = None
    if result.returncode != 0 or answer is None:
        raise LaunchError(
            f"`databricks {' '.join(args[:2])}` failed for the CLI profile {profile}. "
            f"Sign in with `databricks auth login --profile {profile}`. {result.stderr.strip()}".rstrip()
        )
    return answer


def workspace_host(profile):
    host = (databricks(profile, "auth", "describe").get("details") or {}).get("host")
    if not host:
        raise LaunchError(f"no workspace URL in the CLI profile {profile}.")
    return host.rstrip("/")


def client_id(profile):
    found = databricks(profile, "service-principals", "list", "--filter", f'displayName eq "{SERVICE_PRINCIPAL}"')
    if len(found) != 1 or not found[0].get("applicationId"):
        raise LaunchError(f"found {len(found)} service principals named {SERVICE_PRINCIPAL}, expected one.")
    return found[0]["applicationId"]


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
        raise LaunchError("the sandbox isn't running. Start it with `launch`.")
    return sandbox


def policy(modal, args):
    # Everyone's Modal tokens share one issuer and audience, so the subject has to be an ID
    # Modal assigns. An App's name, or `sub`, which changes per container, won't do.
    app = modal.App.lookup(APP, create_if_missing=True)
    oidc = {
        "issuer": "https://oidc.modal.com",
        "audiences": ["oidc.modal.com"],
        "subject_claim": "app_id",
        "subject": app.app_id,
    }
    print(json.dumps({"description": f"Modal App {APP} (#20)", "oidc_policy": oidc}, indent=2))


def store_secret(modal, args):
    if sys.stdin.isatty():
        raise LaunchError("pipe in the output of `databricks account service-principal-secrets create`.")
    try:
        value = json.load(sys.stdin)["secret"]
    except (ValueError, KeyError, TypeError):
        value = None
    if not isinstance(value, str) or not value:
        # No detail: the input may hold the secret.
        raise LaunchError('no "secret" in the JSON on standard input.') from None
    try:
        modal.Secret.objects.create(args.secret_name, {SECRET_KEY: value})
    except modal.exception.AlreadyExistsError as exc:
        raise LaunchError(
            f"the Modal Secret {args.secret_name} exists. Run `modal secret delete {args.secret_name}` first."
        ) from exc
    print(f"Stored it in the Modal Secret {args.secret_name}.")


def launch(modal, args):
    already = f"{NAME} is already running. Stop it first to change its settings."
    if running_sandbox(modal) is not None:
        print(already)
        return

    host = workspace_host(args.profile)
    env = {
        "DATABRICKS_HOST": host,
        "DATABRICKS_CLIENT_ID": client_id(args.profile),
        "SANDBOX_HOST_ID": host_id(host),
        "SANDBOX_HOST_NAME": NAME,
        "SANDBOX_SIGN_IN": args.sign_in,
        "SANDBOX_GITHUB_SECRET": args.github_secret,
    }
    secrets = []
    if args.sign_in == "secret":
        secret = modal.Secret.from_name(args.secret_name, required_keys=[SECRET_KEY])
        try:
            secret.hydrate()
        except (modal.exception.NotFoundError, modal.exception.InvalidError) as exc:
            raise LaunchError(
                f"no Modal Secret {args.secret_name} with a {SECRET_KEY}. Create it with `store-secret`."
            ) from exc
        secrets.append(secret)

    app = modal.App.lookup(APP, create_if_missing=True)
    print("Building the image if it changed. The first time takes some minutes.")
    try:
        with modal.enable_output():
            modal.Sandbox.create(
                *IN_SANDBOX,
                "run",
                app=app,
                name=NAME,  # unique among running sandboxes: a second launch can't start another
                tags={"project": "ixian-forge", "issue": "20"},
                image=modal.Image.from_dockerfile(HERE / "Dockerfile", context_dir=HERE),
                env=env,
                secrets=secrets,
                include_oidc_identity_token=args.sign_in == "federation",
                timeout=args.hours * 60 * 60,
                # The request is also the limit, so the cost can't burst past it.
                cpu=(CPU, CPU),
                memory=(MEMORY_MIB, MEMORY_MIB),
            )
    except modal.exception.AlreadyExistsError:
        print(already)
        return
    print(f"Started {NAME} for at most {args.hours} h. Check it with `status` and `logs`.")


def run_in_sandbox(sandbox, *args):
    process = sandbox.exec(*IN_SANDBOX, *args)
    output, errors = process.stdout.read(), process.stderr.read()
    code = process.wait()
    print(output, end="")
    if code != 0:
        raise LaunchError(errors.strip().removeprefix("error: ") or f"exit code {code} in the sandbox")


def status(modal, args):
    try:
        sandbox = modal.Sandbox.from_name(APP, NAME, include_terminated=True)
    except modal.exception.NotFoundError:
        print(f"{NAME} has never run.")
        return
    state = sandbox.status()
    why = f" ({state.termination_reason_name}, exit code {state.exit_code})" if state.termination_reason_name else ""
    print(f"Sandbox: {state.state_name}{why}, since {state.since:%Y-%m-%d %H:%M} UTC")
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
    model = ["--model", args.model] if args.model else []
    run_in_sandbox(sandbox, "session", "--operator", operator, "--title", args.title, *model)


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
    parser.add_argument("--profile", default="adb-ixian-forge", help="the Operator's Databricks CLI profile")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in (("policy", policy), ("status", status), ("sessions", sessions), ("stop", stop)):
        commands.add_parser(name).set_defaults(function=function)

    start = commands.add_parser("launch")
    start.add_argument("--hours", type=hours, default=4, help="the sandbox's lifetime (default 4, at most 24)")
    start.add_argument("--sign-in", choices=["federation", "secret"], default="federation")
    start.add_argument("--secret-name", default=SECRET, help="the Modal Secret for --sign-in secret")
    start.add_argument(
        "--github-secret",
        type=secret_name,
        default=GITHUB_SECRET,
        help="the Unity Catalog secret with the agent's GitHub token (its name, never the token)",
    )
    start.set_defaults(function=launch)

    store = commands.add_parser("store-secret")
    store.add_argument("--secret-name", default=SECRET)
    store.set_defaults(function=store_secret)

    show = commands.add_parser("logs")
    show.add_argument("--lines", type=int, default=100)
    show.set_defaults(function=logs)

    create = commands.add_parser("session")
    create.add_argument("--title", default="Cloud Agent (Modal)")
    create.add_argument("--model", help="a model service; by default the Coding Agent Configuration's")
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
