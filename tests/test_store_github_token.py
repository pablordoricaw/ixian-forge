"""Tests for agents/modal-sandbox-host/store_github_token.py.

gh, Databricks and the terminal are faked. GitHub is a server on this machine,
so that real requests, headers and redirects are checked.
"""

import contextlib
import getpass
import importlib.util
import io
import json
import logging
import subprocess
import sys
import threading
import traceback
import types
import unittest
import warnings
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

SCRIPTS = Path(__file__).resolve().parent.parent / "agents" / "modal-sandbox-host"
PAT = "github_pat_" + "T0ken_" * 6
GH_TOKEN = "gho_" + "Gh0Token" * 5
EXPIRY = "2027-01-26 12:00:00 UTC"
EXPIRES = datetime(2027, 1, 26, 12, tzinfo=timezone.utc)
STATUS = ["gh", "auth", "status", "--active", "--json", "hosts", "--hostname", "github.com"]
TOKEN = ["gh", "auth", "token", "--hostname", "github.com"]


def load(name):
    spec = importlib.util.spec_from_file_location(f"modal_sandbox_host_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load("store_github_token")


class DatabricksError(Exception):
    pass


class NotFound(DatabricksError):
    pass


class PermissionDenied(DatabricksError):
    pass


class FakeDatabricks:
    """The parts of databricks-sdk 0.180.0 the script uses, and what was asked of them."""

    NotFound = NotFound
    Timestamp = staticmethod(lambda seconds: seconds)
    FieldMask = staticmethod(list)

    def __init__(self, stored=None):
        self.stored = stored
        self.writes = []
        self.client_error = self.lookup_error = self.write_error = self.clear_error = None
        self.keeps_expiry = False
        self.session = types.SimpleNamespace(max_redirects=30)

    @staticmethod
    def Secret(**fields):
        return types.SimpleNamespace(**{"expire_time": None, **fields})

    def WorkspaceClient(self, profile):
        if self.client_error:
            raise self.client_error
        self.profile = profile
        api_client = types.SimpleNamespace(_api_client=types.SimpleNamespace(_session=self.session))
        return types.SimpleNamespace(secrets_uc=self, api_client=api_client)

    def get_secret(self, full_name):  # it takes no include_value, so asking for the value fails
        self.looked_up = full_name
        if self.lookup_error:
            raise self.lookup_error
        if self.stored is None:
            raise NotFound("no such secret")
        return self.stored

    def create_secret(self, secret):
        self.writes.append(("create", secret, None))
        if self.write_error:
            raise self.write_error
        return secret

    def update_secret(self, full_name, secret, update_mask):
        assert full_name == script.FULL_NAME
        self.writes.append(("update", secret, update_mask))
        error = self.write_error if "value" in update_mask else self.clear_error
        if error:
            raise error
        return types.SimpleNamespace(expire_time=1 if self.keeps_expiry else None)


class GitHub(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Authorization")))
        status, headers, body = self.server.answers.get(self.path, (404, {}, {"message": "Not Found"}))
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class StoreGitHubTokenTest(unittest.TestCase):
    def serve(self):
        server = HTTPServer(("127.0.0.1", 0), GitHub)
        server.requests, server.answers = [], {}
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        self.addCleanup(logging.disable, logging.NOTSET)
        self.github, self.api = self.serve()
        self.user()
        self.databricks = FakeDatabricks()
        self.pasted = PAT
        self.answer = AssertionError("asked for a confirmation")
        self.terminal = True
        self.login = {"state": "success", "login": "octocat", "scopes": "repo, workflow"}
        self.gh_token = subprocess.CompletedProcess([], 0, GH_TOKEN + "\n", "")
        self.gh_error = None
        self.commands = []

    def user(self, status=200, body=None, **headers):
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        self.github.answers["/user"] = (status, headers, {"login": "octocat"} if body is None else body)

    def run_gh(self, command, **kwargs):
        self.commands.append(command)
        if self.gh_error:
            raise self.gh_error
        if command == TOKEN:
            if isinstance(self.gh_token, BaseException):
                raise self.gh_token
            return self.gh_token
        self.assertEqual(command, STATUS)
        hosts = {"github.com": [self.login]} if self.login else {}
        output = self.login if isinstance(self.login, str) else json.dumps({"hosts": hosts})
        return subprocess.CompletedProcess(command, 0, output, "")

    def run_main(self, *argv):
        """Run the script. Whatever happens, no output and no traceback may hold a token."""
        out, err, raised = io.StringIO(), io.StringIO(), []
        out.isatty = lambda: self.terminal
        real_store = script.store

        def store(args):
            try:
                real_store(args)
            except BaseException:
                raised.append(traceback.format_exc())
                raise

        def give(value):
            def answer(prompt=""):
                print(prompt, end="")
                if isinstance(value, BaseException):
                    raise value
                return value

            return answer

        with (
            mock.patch.object(script, "API", self.api),
            mock.patch.object(script, "store", store),
            mock.patch.object(script, "databricks_sdk", lambda: self.databricks),
            mock.patch.object(script.subprocess, "run", self.run_gh),
            mock.patch.object(script.webbrowser, "open") as self.browser,
            mock.patch.object(script.getpass, "getpass", give(self.pasted)),
            mock.patch("builtins.input", give(self.answer)),
            mock.patch.object(sys, "stdin", types.SimpleNamespace(isatty=lambda: self.terminal)),
            mock.patch.dict("os.environ", {"no_proxy": "*", "DATABRICKS_HOST": "https://other.example.com"}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = script.main(list(argv))
            self.assertNotIn("DATABRICKS_HOST", script.os.environ)
        text = out.getvalue() + err.getvalue() + "".join(raised)
        for token in (PAT, GH_TOKEN):
            self.assertNotIn(token, text)
            self.assertNotIn(token, str(self.commands))
        self.assertEqual(code == 0, not raised)
        return code, out.getvalue(), err.getvalue()

    def assert_refused(self, message, *argv):
        code, out, err = self.run_main(*argv)
        self.assertEqual(code, 1)
        self.assertIn(message, err)
        self.assertEqual(self.databricks.writes, [])
        return out

    # Storing

    def test_a_missing_secret_is_created(self):
        self.user(GitHub_Authentication_Token_Expiration=EXPIRY)
        code, out, err = self.run_main()
        self.assertEqual((code, err), (0, ""))
        [(action, secret, _)] = self.databricks.writes
        self.assertEqual(action, "create")
        self.assertEqual(
            (secret.catalog_name, secret.schema_name, secret.name, secret.value, secret.expire_time),
            ("adb_ixian_forge", "agent_secrets", "github_credential", PAT, EXPIRES.timestamp()),
        )
        self.assertEqual(secret.comment, "Fine-grained GitHub token for Cloud Agents. Account: octocat.")
        self.assertIn(f"Created {script.FULL_NAME}. Account: octocat. Expiry: 2027-01-26 12:00 UTC.", out)
        self.assertEqual(self.databricks.profile, "adb-ixian-forge")
        self.assertEqual(self.databricks.looked_up, script.FULL_NAME)
        self.assertEqual(self.databricks.session.max_redirects, 0)
        self.assertEqual(self.github.requests, [("/user", f"Bearer {PAT}")])

    def test_an_existing_secret_is_updated_in_place(self):
        self.databricks.stored = types.SimpleNamespace(expire_time=1)
        self.user(GitHub_Authentication_Token_Expiration="2027-01-26 14:00:00 +0200")
        self.pasted = f"  {PAT}\n"
        code, out, _ = self.run_main("--profile", "other")
        self.assertEqual(code, 0)
        [(action, secret, mask)] = self.databricks.writes
        self.assertEqual((action, mask), ("update", ["value", "comment", "expire_time"]))
        self.assertEqual((secret.value, secret.expire_time), (PAT, EXPIRES.timestamp()))
        self.assertIn("Updated", out)
        self.assertEqual(self.databricks.profile, "other")

    def test_without_an_expiry_an_old_one_is_cleared(self):
        self.databricks.stored = types.SimpleNamespace(expire_time=1)
        code, out, err = self.run_main()
        self.assertEqual((code, err), (0, ""))
        (_, secret, mask), (_, cleared, clear_mask) = self.databricks.writes
        self.assertEqual((secret.value, mask), (PAT, ["value", "comment"]))
        self.assertEqual((cleared.value, cleared.expire_time, clear_mask), (None, None, ["expire_time"]))
        self.assertIn("Expiry: GitHub gave none.", out)

    def test_it_says_so_when_an_old_expiry_stays(self):
        self.databricks.stored = types.SimpleNamespace(expire_time=1)
        for keeps, error in ((True, None), (False, PermissionDenied(PAT)), (False, KeyboardInterrupt())):
            with self.subTest(keeps=keeps, error=error):
                self.databricks.keeps_expiry, self.databricks.clear_error = keeps, error
                code, out, err = self.run_main()
                self.assertEqual(code, 0)
                self.assertIn("Updated", out)
                self.assertIn("may still show the old token's expiry", err)

    def test_without_an_old_expiry_there_is_nothing_to_clear(self):
        self.databricks.stored = types.SimpleNamespace(expire_time=None)
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual([mask for _, _, mask in self.databricks.writes], [["value", "comment"]])

    def test_an_expiry_it_cannot_read_is_not_made_up(self):
        self.user(GitHub_Authentication_Token_Expiration="soon")
        code, out, _ = self.run_main()
        self.assertEqual((code, self.databricks.writes[0][1].expire_time), (0, None))
        self.assertIn("can't read", out)

    def test_only_not_found_means_missing(self):
        for error in (PermissionDenied("not yours"), ConnectionError("offline"), ValueError("no such profile")):
            with self.subTest(error=error):
                self.databricks.lookup_error = error
                out = self.assert_refused(str(error))
                self.assertEqual(out, "")  # so it never asked for a token
        self.databricks.lookup_error, self.databricks.client_error = None, NotFound("no such workspace")
        self.assert_refused("no such workspace")
        self.assertEqual(self.github.requests, [])

    def test_a_failed_write_shows_only_the_type_of_the_error(self):
        for stored in (None, types.SimpleNamespace(expire_time=None)):
            for error in (PermissionDenied(f"body: {PAT}"), ConnectionError(PAT), KeyboardInterrupt(PAT)):
                with self.subTest(stored=stored, error=type(error)):
                    self.databricks.stored, self.databricks.write_error = stored, error
                    code, out, err = self.run_main()
                    self.assertEqual(code, 1)
                    self.assertIn(f"failed ({type(error).__name__})", err)
                    self.assertIn("may have been stored", err)
                    self.assertNotRegex(out, "Created|Updated")

    def test_it_is_the_secret_the_sandbox_reads_by_default(self):
        self.assertEqual(script.FULL_NAME, load("launch").GITHUB_SECRET)

    # A fine-grained token

    def test_the_link_fills_in_the_form(self):
        _, out, _ = self.run_main("--days", "7")
        [link] = [line.strip() for line in out.splitlines() if "https://" in line]
        self.browser.assert_called_once_with(link)
        self.assertEqual(link.partition("?")[0], "https://github.com/settings/personal-access-tokens/new")
        fields = {name: value for name, [value] in parse_qs(urlsplit(link).query).items()}
        self.assertLessEqual(len(fields.pop("name")), 40)
        self.assertTrue(fields.pop("description"))
        self.assertEqual(fields, {"expires_in": "7", "contents": "write", "pull_requests": "write"})
        self.assertIn("Only select repositories", out)

    def test_days_and_repo_are_checked(self):
        for option in (["--days", "0"], ["--days", "367"], ["--repo", "name"], ["--repo", "a/.."], ["--repo", "a/b?c"]):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()):
                self.assertRaises(SystemExit, script.parse, option)

    def test_the_wrong_input_is_refused_before_github_sees_it(self):
        for pasted, message in (
            (GH_TOKEN, "isn't a fine-grained token"),
            (f"{PAT} {PAT}", "isn't a fine-grained token"),
            (PAT + "\nX-Header: 1", "isn't a fine-grained token"),
            ("", "no token was pasted"),
            ("  \n", "no token was pasted"),
            (EOFError(), "no token was pasted"),
        ):
            with self.subTest(pasted=pasted):
                self.pasted = pasted
                self.assert_refused(message)
        self.assertEqual(self.github.requests, [])

    def test_it_needs_a_terminal(self):
        self.terminal = False
        for option in ([], ["--use-gh-token"]):
            code, out, err = self.run_without_a_terminal(*option)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("needs a terminal", err)

    def run_without_a_terminal(self, *argv):
        # As a real process, which also shows that nothing else is needed to get this far.
        command = [sys.executable, "-B", str(SCRIPTS / "store_github_token.py"), *argv]
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        return result.returncode, result.stdout, result.stderr

    def test_it_never_asks_where_the_token_would_show(self):
        def warn(prompt):
            warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning)
            self.fail("went on to read the token")

        ask = script.ask_for_token
        with mock.patch.object(script, "ask_for_token", lambda days: self.ask_with(warn, ask, days)):
            self.assert_refused("can't hide what you paste")

    @staticmethod
    def ask_with(getpass_function, ask, days):
        with mock.patch.object(script.getpass, "getpass", getpass_function):
            return ask(days)

    # GitHub

    def test_a_token_github_does_not_accept_is_not_stored(self):
        for status, body, message in (
            (401, {"message": f"Bad credentials {PAT}"}, "refuses this token"),
            (403, {"message": PAT}, "HTTP 403"),
            (500, PAT.encode(), "HTTP 500"),
            (200, {"login": f"{PAT} {PAT}"}, "didn't say whose"),
            (200, [], "didn't say whose"),
            (200, PAT.encode(), "couldn't check the token with GitHub (JSONDecodeError)"),
        ):
            with self.subTest(status=status, body=body):
                self.user(status, body)
                self.assert_refused(message)

    def test_github_out_of_reach(self):
        self.api = "http://127.0.0.1:1"
        self.assert_refused("couldn't check the token with GitHub (URLError)")

    def test_a_redirect_does_not_get_the_token(self):
        other, address = self.serve()
        for status in (301, 302, 307, 308):
            self.user(status, Location=f"{address}/user")
            self.assert_refused(f"HTTP {status}")
        self.assertEqual(other.requests, [])

    def test_a_repo_check_says_what_it_proves(self):
        self.github.answers["/repos/o/private"] = (200, {}, {"private": True})
        self.github.answers["/repos/o/public"] = (200, {}, {"private": False})
        code, out, _ = self.run_main("--repo", "o/private", "--repo", "o/public")
        self.assertEqual(code, 0)
        self.assertIn("o/private: private, and the token can see it. This doesn't show that it can push.", out)
        self.assertIn("o/public: public, so any token can see it. This doesn't show", out)

    def test_a_repo_out_of_reach_stops_it(self):
        self.github.answers["/repos/o/moved"] = (301, {"Location": f"{self.api}/repositories/1"}, {})
        self.github.answers["/repos/o/broken"] = (502, {}, {})
        for repo, message in (("missing", "can't reach o/missing"), ("moved", "renamed"), ("broken", "HTTP 502")):
            with self.subTest(repo=repo):
                self.assert_refused(message, "--repo", f"o/{repo}")

    # gh's token

    def test_a_yes_stores_the_gh_token(self):
        for answer in ("yes", " YES "):
            self.answer, self.databricks = answer, FakeDatabricks()
            code, out, _ = self.run_main("--use-gh-token")
            self.assertEqual(code, 0)
            [(_, secret, _)] = self.databricks.writes
            self.assertEqual(secret.value, GH_TOKEN)
            self.assertIn("own gh login", secret.comment)
            for text in ("Account: octocat", "repo, workflow", "act as you", "revoke it on GitHub", "no expiry"):
                self.assertIn(text, out)
            self.browser.assert_not_called()

    def test_anything_but_yes_leaves_the_gh_token_unread(self):
        for answer in ("no", "", "y", "yes please", EOFError()):
            with self.subTest(answer=answer):
                self.answer = answer
                self.assert_refused("not confirmed", "--use-gh-token")
        self.assertNotIn(TOKEN, self.commands)
        self.assertEqual(self.github.requests, [])

    def test_gh_missing_or_signed_out(self):
        self.gh_error = FileNotFoundError("gh")
        self.assert_refused("gh isn't installed", "--use-gh-token")
        self.gh_error = PermissionError("gh")
        self.assert_refused("couldn't run gh (PermissionError)", "--use-gh-token")
        self.gh_error, self.login = None, None
        self.assert_refused("isn't signed in", "--use-gh-token")
        self.login = {"state": "error", "login": "octocat"}
        self.assert_refused("doesn't work", "--use-gh-token")
        self.assertNotIn(TOKEN, self.commands)

    def test_an_older_gh_says_less(self):
        self.login, self.answer = "unknown flag: --json", "yes"
        code, out, _ = self.run_main("--use-gh-token")
        self.assertEqual(code, 0)
        self.assertIn("Account: unknown", out)
        self.gh_token = subprocess.CompletedProcess([], 1, "", "no oauth token found")
        self.databricks = FakeDatabricks()
        self.assert_refused("gh has no token", "--use-gh-token")

    def test_what_gh_returns_is_checked(self):
        self.answer = "yes"
        for output in ("ghs_" + "x" * 40, f"{GH_TOKEN}\n{GH_TOKEN}", "a warning"):
            with self.subTest(output=output):
                self.gh_token = subprocess.CompletedProcess([], 0, output, "")
                self.assert_refused("doesn't look like", "--use-gh-token")
        self.assertEqual(self.github.requests, [])

    def test_the_account_must_be_the_one_shown(self):
        self.answer = "yes"
        self.user(body={"login": "hubot"})
        self.assert_refused("hubot's, not octocat's", "--use-gh-token")

    def test_a_login_gh_renews_gets_a_warning(self):
        self.answer = "no"
        self.login["refreshable"] = True
        self.assertIn("then stops working", self.assert_refused("not confirmed", "--use-gh-token"))

    # Interrupted

    def test_ctrl_c_stores_nothing_and_shows_no_traceback(self):
        stop = KeyboardInterrupt()
        for option, changes in (
            ([], {"pasted": stop}),
            (["--use-gh-token"], {"answer": stop}),
            (["--use-gh-token"], {"answer": "yes", "gh_token": stop}),
        ):
            with self.subTest(changes=changes), mock.patch.multiple(self, **changes):
                code, _, err = self.run_main(*option)
                self.assertEqual((code, self.databricks.writes), (130, []))
                self.assertIn("Interrupted", err)
        with mock.patch.object(script.json, "load", side_effect=stop):
            self.assertEqual(self.run_main()[0], 130)
        self.assertEqual(self.databricks.writes, [])

    def test_an_error_nobody_expected_shows_only_its_type(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            script.show_only_the_type(ValueError, ValueError(PAT), None)
        self.assertIn("ValueError", error.getvalue())
        self.assertNotIn(PAT, error.getvalue())


if __name__ == "__main__":
    unittest.main()
