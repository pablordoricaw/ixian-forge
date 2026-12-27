# /// script
# requires-python = ">=3.12"
# dependencies = ["databricks-sdk==0.180.0"]
# ///
"""Store the Cloud Agents' GitHub token in Unity Catalog, as the Operator.

    mise run agents:sandbox:github-token                      # a fine-grained token you create and paste
    mise run agents:sandbox:github-token -- --use-gh-token    # your own gh login instead: far broader

GitHub has no API that creates a personal access token, so this opens GitHub's
form with the fields filled in, and asks for the token. It checks the token with
GitHub, then creates the secret, or updates it in place so that its grant stays.

The token is never printed, passed as an argument or written to disk here. So no
error shows text from a library or a server once the token is known: that text
could repeat the token. Nor is one error raised from another, as Python would
print both.
"""

import argparse
import getpass
import http.client
import json
import logging
import os
import re
import subprocess
import sys
import types
import urllib.error
import urllib.request
import warnings
import webbrowser
from datetime import datetime, timezone
from urllib.parse import urlencode

CATALOG, SCHEMA, NAME = SECRET = ("adb_ixian_forge", "agent_secrets", "github_credential")
FULL_NAME = ".".join(SECRET)
SERVICE_PRINCIPAL = "sp-cloud-agents"
DEFAULT_DAYS = 30
MAX_DAYS = 366  # GitHub's limit

FORM = "https://github.com/settings/personal-access-tokens/new"
API = "https://api.github.com"
EXPIRY_HEADER = "GitHub-Authentication-Token-Expiration"
TIMEOUT_S = 30

# Letters, digits and underscores only: github_access.py accepts nothing else in the sandbox.
FINE_GRAINED = r"github_pat_[A-Za-z0-9_]{20,}"
ANY_USER_TOKEN = rf"{FINE_GRAINED}|gh[opu]_[A-Za-z0-9_]{{20,}}"

GH_WARNING = """
This stores your own GitHub login, the one `gh` uses on this laptop, for Cloud Agents:

  - Cloud Agents, and anything they run, can then read it.
  - With it they can act as you, on every repo and with every permission it covers.
  - It isn't limited to repos you choose, and it may have no expiry.
  - To take it back you have to revoke it on GitHub, which signs `gh` out on this laptop.

A fine-grained token is safer. Run this without --use-gh-token to store one.
"""


class StoreError(Exception):
    pass


def require_terminal():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise StoreError("this needs a terminal, to ask you without showing what you paste. Nothing was changed.")


def form_link(days):
    """GitHub's form for a fine-grained token, filled in. The repos can't be filled in."""
    today = datetime.now().date()  # GitHub wants a different name for each token, at most 40 characters
    fields = {
        "name": f"ixian-forge Cloud Agents {today}",
        "description": "Lets ixian-forge Cloud Agents push branches and open PRs.",
        "expires_in": days,
        "contents": "write",
        "pull_requests": "write",
    }
    return f"{FORM}?{urlencode(fields)}"


def ask_for_token(days):
    link = form_link(days)
    print(
        f"Create a fine-grained token on GitHub:\n\n  {link}\n\n"
        "The form is filled in, except for the repos. Under Repository access, choose\n"
        "Only select repositories, and pick the ones Cloud Agents may push to.",
        flush=True,
    )
    try:
        webbrowser.open(link)
    except (OSError, webbrowser.Error):
        pass  # the link is on the screen
    try:
        with warnings.catch_warnings():
            # Without a terminal it can control, getpass warns and then shows what is typed.
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Paste the token (it isn't shown), then press Enter: ").strip()
    except getpass.GetPassWarning:
        token = None
    except EOFError:
        token = ""
    if token is None:
        raise StoreError("this terminal can't hide what you paste. Nothing was changed.")
    if not token:
        raise StoreError("no token was pasted. Nothing was changed.")
    if not re.fullmatch(FINE_GRAINED, token):
        raise StoreError("that isn't a fine-grained token, which starts with github_pat_. Nothing was changed.")
    return token


def run_gh(*args):
    """Run gh for github.com. Its output can hold the token, so never show it."""
    try:
        return subprocess.run(
            ["gh", *args, "--hostname", "github.com"], capture_output=True, encoding="utf-8", errors="replace"
        )
    except FileNotFoundError:
        problem = "gh isn't installed."
    except OSError as exc:
        problem = f"couldn't run gh ({type(exc).__name__})."
    raise StoreError(f"{problem} Nothing was changed.")


def gh_login():
    """What gh says about its active login, without the token. Empty if this gh can't say."""
    result = run_gh("auth", "status", "--active", "--json", "hosts")
    try:
        entries = json.loads(result.stdout)["hosts"].get("github.com") or []
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}  # an older gh, without --json
    login = entries[0] if entries else None
    if login is None:
        raise StoreError("gh isn't signed in to github.com. Run `gh auth login`. Nothing was changed.")
    if login.get("state") not in ("success", "timeout"):
        raise StoreError("gh's login for github.com doesn't work. See `gh auth status`. Nothing was changed.")
    return login


def take_gh_token():
    """Return gh's token and the account gh names for it, but only after a clear yes."""
    login = gh_login()
    print(GH_WARNING)
    print(f"  Account: {login.get('login') or 'unknown'}")
    print(f"  Scopes:  {login.get('scopes') or 'unknown'}")
    if login.get("refreshable"):
        print("\n  gh renews this login from time to time. The stored copy then stops working.")
    try:
        answer = input("\nType yes to store it anyway [no]: ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        raise StoreError("not confirmed. The token wasn't read, and nothing was changed.")

    result = run_gh("auth", "token")
    token = result.stdout.strip()
    if result.returncode != 0 or not token:
        raise StoreError("gh has no token for github.com. Run `gh auth login`. Nothing was changed.")
    if not re.fullmatch(ANY_USER_TOKEN, token):
        raise StoreError("what gh returned doesn't look like a user's GitHub token. Nothing was changed.")
    return token, login.get("login")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Treats a redirect as an error, so that the token never follows one to another host."""

    def redirect_request(self, *args):
        return None


def github(token, path):
    """GET from GitHub's API. Returns the status, the headers and the JSON, which is None after an error."""
    request = urllib.request.Request(
        API + path, headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT_S) as response:
            return response.status, response.headers, json.load(response)
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, exc.headers, None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        failure = type(exc).__name__
    raise StoreError(f"couldn't check the token with GitHub ({failure}). Nothing was changed.")


def read_expiry(text):
    """The header's date as go-github reads it too: with "UTC" or with an offset."""
    return datetime.strptime(re.sub(r" UTC$", " +0000", text.strip()), "%Y-%m-%d %H:%M:%S %z")


def check_token(token, expected_login=None):
    """Return the token's account, its expiry or None, and that expiry in words."""
    status, headers, user = github(token, "/user")
    if status == 401:
        raise StoreError("GitHub refuses this token: it is wrong, expired or revoked. Nothing was changed.")
    login = user.get("login") if isinstance(user, dict) else None
    if status != 200 or not isinstance(login, str) or not re.fullmatch(r"[\w-]+", login, re.ASCII):
        raise StoreError(f"GitHub didn't say whose token this is (HTTP {status}). Nothing was changed.")
    if expected_login and login != expected_login:
        raise StoreError(f"gh's token is {login}'s, not {expected_login}'s as shown. Nothing was changed.")

    text = headers.get(EXPIRY_HEADER)
    if not text:
        return login, None, "GitHub gave none"
    try:
        expires = read_expiry(text)
    except ValueError:
        return login, None, "GitHub gave one that this script can't read"
    return login, expires, f"{expires.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC"


def check_repo(token, repo):
    """Say exactly what reaching the repo proves. Whether the token may push only shows when it does."""
    status, _, found = github(token, f"/repos/{repo}")
    if status in (301, 302, 307, 308):
        raise StoreError(f"{repo} was renamed or moved. Use its new name. Nothing was changed.")
    if status in (403, 404):
        raise StoreError(f"the token can't reach {repo}, or there is no such repo. Nothing was changed.")
    if status != 200 or not isinstance(found, dict):
        raise StoreError(f"couldn't check {repo} (HTTP {status} from GitHub). Nothing was changed.")
    if found.get("private") is True:
        print(f"{repo}: private, and the token can see it. This doesn't show that it can push.")
    else:
        print(f"{repo}: public, so any token can see it. This doesn't show that you chose it, or that it can push.")


def databricks_sdk():
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.common.types.fieldmask import FieldMask
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.catalog import Secret
    from google.protobuf.timestamp_pb2 import Timestamp

    return types.SimpleNamespace(
        WorkspaceClient=WorkspaceClient, FieldMask=FieldMask, NotFound=NotFound, Secret=Secret, Timestamp=Timestamp
    )


def find_secret(sdk, profile):
    """Return the client, and the stored secret without its value, or None if there is none.

    This comes before the token is known, so its errors can show the server's text.
    """
    # The SDK prefers these to the profile, so one of them could send the token to another workspace.
    for name in [each for each in os.environ if each.startswith("DATABRICKS_")]:
        if name not in ("DATABRICKS_CONFIG_FILE", "DATABRICKS_CLI_PATH"):
            del os.environ[name]
    try:
        client = sdk.WorkspaceClient(profile=profile)
        # The SDK follows redirects, and a 307 or 308 would send the token along. It has no setting for that.
        client.api_client._api_client._session.max_redirects = 0
        try:
            return client, client.secrets_uc.get_secret(FULL_NAME)
        except sdk.NotFound:
            return client, None
    except Exception as exc:
        problem = f"{type(exc).__name__}: {exc}"
    raise StoreError(
        f"couldn't look up {FULL_NAME} with the CLI profile {profile}. Nothing was changed. "
        f"If you aren't signed in, run `databricks auth login --profile {profile}`. {problem}"
    )


def write_secret(sdk, client, stored, token, comment, expires):
    """Create the secret, or update it in place. Returns a warning, or None."""
    names = {"catalog_name": CATALOG, "schema_name": SCHEMA, "name": NAME}
    expire_time = sdk.Timestamp(seconds=int(expires.timestamp())) if expires else None
    secret = sdk.Secret(**names, value=token, comment=comment, expire_time=expire_time)
    fields = ["value", "comment"] + (["expire_time"] if expires else [])
    try:
        if stored is None:
            client.secrets_uc.create_secret(secret)
        else:
            client.secrets_uc.update_secret(FULL_NAME, secret, sdk.FieldMask(fields))
        failure = None
    except BaseException as exc:  # Ctrl-C too. Only the type: the text could repeat what we sent.
        failure = type(exc).__name__
    if failure:
        raise StoreError(
            f"storing the token in Databricks failed ({failure}). It may have been stored all the same. "
            "Run this again. If you don't, and you made the token for this, revoke it on GitHub."
        )
    if stored is None or expires or not stored.expire_time:
        return None

    # The old token's expiry would stay behind. The API doesn't say how to clear one, so do
    # it apart from the token, and look at the answer.
    try:
        cleared = sdk.Secret(**names, value=None)
        answer = client.secrets_uc.update_secret(FULL_NAME, cleared, sdk.FieldMask(["expire_time"]))
        if not answer.expire_time:
            return None
    except BaseException:
        pass
    return "warning: the secret may still show the old token's expiry in Databricks. That is only a label."


def store(args):
    require_terminal()
    try:
        sdk = databricks_sdk()
    except ImportError:
        sdk = None
    if sdk is None:
        raise StoreError("the Databricks SDK is missing. Start this script with `uv run`.")
    client, stored = find_secret(sdk, args.profile)  # first, so that a bad sign-in stops us before there is a token

    if args.use_gh_token:
        token, expected_login = take_gh_token()
        kind = "The Operator's own gh login"
    else:
        token, expected_login = ask_for_token(args.days), None
        kind = "Fine-grained GitHub token"
    login, expires, expiry = check_token(token, expected_login)
    print(f"GitHub accepts the token. Account: {login}. Expiry: {expiry}.")
    for repo in args.repo:
        check_repo(token, repo)

    warning = write_secret(sdk, client, stored, token, f"{kind} for Cloud Agents. Account: {login}.", expires)
    print(f"{'Created' if stored is None else 'Updated'} {FULL_NAME}. Account: {login}. Expiry: {expiry}.")
    if warning:
        print(warning, file=sys.stderr)
    print(
        "A running sandbox uses it at the next git or gh command, if it was launched with this secret's\n"
        f"name (the default) and {SERVICE_PRINCIPAL} has READ SECRET on it. The first time, add that grant with\n"
        "`mise run workspace:plan` and `mise run workspace:apply`."
    )


def days(text):
    value = int(text)
    if not 1 <= value <= MAX_DAYS:
        raise argparse.ArgumentTypeError(f"must be 1 to {MAX_DAYS}, GitHub's limit")
    return value


def repo_name(text):
    if not re.fullmatch(r"[\w-]+/(?!\.\.?$)[\w.-]+", text, re.ASCII):
        raise argparse.ArgumentTypeError("must be OWNER/NAME")
    return text


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--days",
        type=days,
        default=DEFAULT_DAYS,
        help=f"days until the new token expires, as filled in on GitHub's form (default {DEFAULT_DAYS})",
    )
    parser.add_argument(
        "--use-gh-token",
        action="store_true",
        help="store your own gh login instead, after a confirmation; Cloud Agents can then act as you",
    )
    parser.add_argument(
        "--repo",
        type=repo_name,
        action="append",
        default=[],
        metavar="OWNER/NAME",
        help="check that the token can see this repo, not that it can push; can be repeated",
    )
    parser.add_argument("--profile", default="adb-ixian-forge", help="the Operator's Databricks CLI profile")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    logging.disable()  # the SDK can log what it sends
    try:
        store(args)
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted. The token is only stored for sure if it says Created or Updated above.", file=sys.stderr)
        return 130
    return 0


def show_only_the_type(kind, error, trace):
    """For an error nobody expected: a normal traceback could show the token."""
    print(f"error: {kind.__name__}. Its details aren't shown, because they could hold the token.", file=sys.stderr)


if __name__ == "__main__":
    sys.excepthook = show_only_the_type
    sys.exit(main())
