"""Tests for spikes/modal-sandbox-host, with Modal and every command faked."""

import contextlib
import fcntl
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SPIKE = Path(__file__).resolve().parent.parent / "spikes" / "modal-sandbox-host"
HOST = "https://adb-1234567890123456.7.azuredatabricks.net"
CLIENT_ID = "00000000-0000-0000-0000-000000000000"
OPERATOR = "operator@example.com"


def load(name):
    spec = importlib.util.spec_from_file_location(f"spike_{name}", SPIKE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launch = load("launch")
sandbox_host = load("sandbox_host")


class NotFoundError(Exception):
    pass


class AlreadyExistsError(Exception):
    pass


class InvalidError(Exception):
    pass


class AuthError(Exception):
    pass


def fake_modal(running=None):
    modal = mock.MagicMock()
    modal.exception = types.SimpleNamespace(
        NotFoundError=NotFoundError,
        AlreadyExistsError=AlreadyExistsError,
        InvalidError=InvalidError,
        AuthError=AuthError,
    )
    modal.App.lookup.return_value.app_id = "ap-fake"
    if running is None:
        modal.Sandbox.from_name.side_effect = NotFoundError
    else:
        modal.Sandbox.from_name.return_value = running
    return modal


def fake_databricks(command, **kwargs):
    """The Operator's CLI profile."""
    answers = {
        "auth": {"details": {"host": HOST + "/"}},
        "service-principals": [{"applicationId": CLIENT_ID}],
        "api": {"user_id": OPERATOR},
    }
    return subprocess.CompletedProcess(command, 0, json.dumps(answers[command[1]]), "")


class LaunchTest(unittest.TestCase):
    def run_launch(self, *argv, modal=None, stdin="", run=fake_databricks):
        """Run launch.py; return its exit code, output and errors."""
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict("sys.modules", {"modal": modal}),
            mock.patch.object(launch.subprocess, "run", side_effect=run),
            mock.patch("sys.stdin", io.StringIO(stdin)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = launch.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_launch_starts_one_named_and_bounded_sandbox(self):
        modal = fake_modal()
        code, _, err = self.run_launch("launch", modal=modal)
        self.assertEqual((code, err), (0, ""))
        modal.Sandbox.create.assert_called_once()
        options = modal.Sandbox.create.call_args.kwargs
        self.assertEqual(options["name"], launch.NAME)
        self.assertEqual(options["tags"]["issue"], "20")
        self.assertEqual(options["timeout"], 4 * 60 * 60)
        self.assertEqual(options["cpu"], (2.0, 2.0))
        self.assertEqual(options["memory"], (4096, 4096))

    def test_federation_uses_the_modal_token_and_no_secret(self):
        modal = fake_modal()
        self.run_launch("launch", modal=modal)
        options = modal.Sandbox.create.call_args.kwargs
        self.assertTrue(options["include_oidc_identity_token"])
        self.assertEqual(options["secrets"], [])
        self.assertEqual(options["env"]["DATABRICKS_CLIENT_ID"], CLIENT_ID)

    def test_nothing_of_the_operator_goes_into_the_sandbox(self):
        modal = fake_modal()
        self.run_launch("launch", modal=modal)
        env = modal.Sandbox.create.call_args.kwargs["env"]
        self.assertEqual(
            set(env),
            {"DATABRICKS_HOST", "DATABRICKS_CLIENT_ID", "SANDBOX_HOST_ID", "SANDBOX_HOST_NAME", "SANDBOX_SIGN_IN"},
        )
        self.assertNotIn(OPERATOR, json.dumps(env))

    def test_secret_sign_in_names_the_modal_secret(self):
        modal = fake_modal()
        code, _, _ = self.run_launch("launch", "--sign-in", "secret", modal=modal)
        self.assertEqual(code, 0)
        modal.Secret.from_name.assert_called_once_with(launch.SECRET, required_keys=[launch.SECRET_KEY])
        options = modal.Sandbox.create.call_args.kwargs
        self.assertEqual(options["secrets"], [modal.Secret.from_name.return_value])
        self.assertFalse(options["include_oidc_identity_token"])

    def test_a_missing_modal_secret_stops_the_launch(self):
        modal = fake_modal()
        modal.Secret.from_name.return_value.hydrate.side_effect = NotFoundError
        code, _, err = self.run_launch("launch", "--sign-in", "secret", modal=modal)
        self.assertEqual(code, 1)
        self.assertIn("store-secret", err)
        modal.Sandbox.create.assert_not_called()

    def test_launching_again_starts_nothing(self):
        modal = fake_modal(running=mock.Mock())
        code, out, _ = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 0)
        self.assertIn("already running", out)
        modal.Sandbox.create.assert_not_called()

    def test_losing_a_race_to_another_launch_is_not_an_error(self):
        modal = fake_modal()
        modal.Sandbox.create.side_effect = AlreadyExistsError
        code, out, _ = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 0)
        self.assertIn("already running", out)

    def test_the_host_id_is_stable_and_what_omnigent_accepts(self):
        self.assertEqual(launch.host_id(HOST), launch.host_id(HOST))
        self.assertRegex(launch.host_id(HOST), r"^[0-9a-f]{32}$")

    def test_a_lifetime_beyond_modals_limit_is_rejected(self):
        for hours in ("0", "25"):
            with self.subTest(hours=hours), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    launch.parse(["launch", "--hours", hours])

    def test_missing_prerequisites_are_named(self):
        def signed_out(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "token expired")

        code, _, err = self.run_launch("launch", modal=None)
        self.assertEqual(code, 1)
        self.assertIn("uv run", err)

        modal = fake_modal()
        modal.Sandbox.from_name.side_effect = AuthError
        code, _, err = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 1)
        self.assertIn("modal token new", err)

        for run, message in ((signed_out, "databricks auth login"), (FileNotFoundError, "isn't installed")):
            with self.subTest(message=message):
                modal = fake_modal()
                code, _, err = self.run_launch("launch", modal=modal, run=run)
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                modal.Sandbox.create.assert_not_called()

    def test_the_policy_matches_an_id_only_this_app_can_have(self):
        code, out, _ = self.run_launch("policy", modal=fake_modal())
        self.assertEqual(code, 0)
        oidc = json.loads(out)["oidc_policy"]
        self.assertEqual((oidc["subject_claim"], oidc["subject"]), ("app_id", "ap-fake"))

    def test_store_secret_reads_standard_input_and_prints_no_secret(self):
        modal = fake_modal()
        code, out, err = self.run_launch("store-secret", modal=modal, stdin='{"secret": "hunter2"}')
        self.assertEqual(code, 0)
        modal.Secret.objects.create.assert_called_once_with(launch.SECRET, {launch.SECRET_KEY: "hunter2"})
        self.assertNotIn("hunter2", out + err)

        code, out, err = self.run_launch("store-secret", modal=modal, stdin='"hunter2"')
        self.assertEqual(code, 1)
        self.assertNotIn("hunter2", out + err)

    def test_status_reports_the_sandbox_and_the_host(self):
        sandbox = mock.Mock()
        sandbox.status.return_value = types.SimpleNamespace(
            state_name="ready",
            termination_reason_name=None,
            is_running=True,
            since=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        process = sandbox.exec.return_value
        process.stdout.read.return_value = "Host online.\n"
        process.stderr.read.return_value = ""
        process.wait.return_value = 0
        code, out, _ = self.run_launch("status", modal=fake_modal(running=sandbox))
        self.assertEqual(code, 0)
        self.assertIn("ready", out)
        self.assertIn("Host online.", out)

    def test_a_failure_in_the_sandbox_is_reported(self):
        sandbox = mock.Mock()
        process = sandbox.exec.return_value
        process.stdout.read.return_value = ""
        process.stderr.read.return_value = "error: the Host is offline.\n"
        process.wait.return_value = 1
        code, _, err = self.run_launch("session", modal=fake_modal(running=sandbox))
        self.assertEqual((code, err), (1, "error: the Host is offline.\n"))
        self.assertIn(OPERATOR, sandbox.exec.call_args.args)

    def test_sessions_are_listed_and_deleted_in_the_sandbox(self):
        for argv in (["sessions"], ["delete-session", "conv_1"]):
            with self.subTest(argv=argv):
                sandbox = mock.Mock()
                process = sandbox.exec.return_value
                process.stdout.read.return_value = process.stderr.read.return_value = ""
                process.wait.return_value = 0
                self.assertEqual(self.run_launch(*argv, modal=fake_modal(running=sandbox))[0], 0)
                sandbox.exec.assert_called_once_with(*launch.IN_SANDBOX, *argv)
                code, _, err = self.run_launch(*argv, modal=fake_modal())
                self.assertEqual(code, 1)
                self.assertIn("isn't running", err)

    def test_stop_ends_the_sandbox_and_can_be_repeated(self):
        sandbox = mock.Mock()
        self.assertEqual(self.run_launch("stop", modal=fake_modal(running=sandbox))[0], 0)
        sandbox.terminate.assert_called_once_with(wait=True)
        self.assertEqual(self.run_launch("stop", modal=fake_modal())[0], 0)


class SandboxHostTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.env = {
            "PATH": "/bin",
            "HOME": str(self.home),
            "DATABRICKS_HOST": HOST,
            "DATABRICKS_CLIENT_ID": CLIENT_ID,
            "SANDBOX_HOST_ID": "a" * 32,
            "SANDBOX_HOST_NAME": "modal-sandbox-host",
            "SANDBOX_SIGN_IN": "federation",
            "MODAL_IDENTITY_TOKEN": "modal-token",
        }
        self.commands = []
        self.me = CLIENT_ID
        self.owner = CLIENT_ID
        self.host_status = "online"
        self.level = 0  # the Operator's grant on the session
        self.sessions = []
        self.configured = 0

    def fake_run(self, command, **kwargs):
        self.commands.append((command, kwargs))
        code, answer = 0, {}
        if command[0] == "ug":
            code = self.configured
        elif command[0] == "omni":
            answer = {"session_id": "conv_1", "url": HOST, "message_queued": False}
        elif command[1] == "current-user":
            answer = {"userName": self.me}
        elif command[3].endswith("/v1/me"):
            answer = {"user_id": CLIENT_ID}
        elif "/v1/hosts/" in command[3]:
            answer = {"owner": self.owner, "status": self.host_status}
        elif command[3].endswith("/permissions"):
            # As Omnigent does: ensure_minimum keeps a stronger grant.
            asked = json.loads(command[command.index("--json") + 1])
            keep = asked.get("ensure_minimum") and self.level > asked["level"]
            self.level = self.level if keep else asked["level"]
            answer = {"user_id": OPERATOR, "level": self.level}
        elif command[2] == "delete":
            answer = {"id": "conv_1", "object": "conversation.deleted", "deleted": True}
        elif "/v1/sessions?" in command[3]:
            answer = {"data": self.sessions, "has_more": False}
        return subprocess.CompletedProcess(command, code, json.dumps(answer), "")

    def run_main(self, *argv):
        """Run sandbox_host.py; return its exit code, errors and the exec call."""
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(sandbox_host, "WORKSPACE", str(self.home / "work")),
            mock.patch.object(sandbox_host.subprocess, "run", side_effect=self.fake_run),
            mock.patch.object(sandbox_host.os, "execvpe") as execute,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            code = sandbox_host.main(list(argv))
        return code, err.getvalue(), execute

    def set_up_host(self):
        """What `run` leaves behind."""
        self.assertEqual(self.run_main("run")[0], 0)
        self.commands.clear()

    def test_run_becomes_a_non_interactive_host_without_credentials_in_its_environment(self):
        code, _, execute = self.run_main("run")
        self.assertEqual(code, 0)
        _, command, env = execute.call_args.args
        self.assertEqual(command[:4], ["omni", "host", "--server", f"{HOST}/api/2.0/omnigent"])
        self.assertIn("--non-interactive", command)
        self.assertEqual(
            env,
            {"PATH": "/bin", "HOME": str(self.home), "DATABRICKS_CONFIG_PROFILE": sandbox_host.PROFILE},
        )

    def test_federation_writes_a_private_profile_that_points_at_the_token(self):
        self.run_main("run")
        profile = self.home / ".databrickscfg"
        token = self.home / ".cloud-agent" / "modal-identity-token"
        self.assertIn("auth_type = file-oidc", profile.read_text())
        # databricks-sdk and the CLI read different keys.
        self.assertIn(f"\noidc_token_filepath = {token}\n", profile.read_text())
        self.assertIn(f"\ndatabricks_id_token_filepath = {token}\n", profile.read_text())
        self.assertEqual(token.read_text(), "modal-token")
        for file in (profile, token):
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_secret_sign_in_writes_an_oauth_profile(self):
        self.env |= {"SANDBOX_SIGN_IN": "secret", "DATABRICKS_CLIENT_SECRET": "hunter2"}
        self.assertEqual(self.run_main("run")[0], 0)
        profile = (self.home / ".databrickscfg").read_text()
        self.assertIn("auth_type = oauth-m2m", profile)
        self.assertIn("client_secret = hunter2", profile)

    def test_a_missing_credential_stops_the_host(self):
        del self.env["MODAL_IDENTITY_TOKEN"]
        code, err, execute = self.run_main("run")
        self.assertEqual(code, 1)
        self.assertIn("MODAL_IDENTITY_TOKEN", err)
        execute.assert_not_called()

    def test_the_host_never_starts_as_someone_else(self):
        self.me = OPERATOR
        code, err, execute = self.run_main("run")
        self.assertEqual(code, 1)
        self.assertIn("not as the service principal", err)
        self.assertNotIn(OPERATOR, err)
        execute.assert_not_called()

    def test_the_host_starts_without_models_but_says_so(self):
        self.configured = 1
        code, err, execute = self.run_main("run")
        self.assertEqual(code, 0)
        self.assertIn("warning", err)
        execute.assert_called_once()

    def test_status_needs_the_service_principal_to_own_an_online_host(self):
        self.set_up_host()
        self.assertEqual(self.run_main("status")[0], 0)
        self.host_status = "offline"
        self.assertEqual(self.run_main("status")[0], 1)
        self.host_status, self.owner = "online", OPERATOR
        self.assertEqual(self.run_main("status")[0], 1)

    def test_the_session_is_created_once_and_shared_as_an_editor(self):
        self.set_up_host()
        for _ in range(2):
            self.assertEqual(self.run_main("session", "--operator", OPERATOR, "--title", "Test")[0], 0)
        created = [command for command, _ in self.commands if command[0] == "omni"]
        self.assertEqual(len(created), 1)
        self.assertIn("a" * 32, created[0])
        grants = [command for command, _ in self.commands if command[:3] == ["databricks", "api", "put"]]
        self.assertEqual(len(grants), 2)
        self.assertIn("/v1/sessions/conv_1/permissions", grants[0][3])
        body = json.loads(grants[0][grants[0].index("--json") + 1])
        self.assertEqual(body, {"user_id": OPERATOR, "level": 2})

    def share(self):
        return self.run_main("session", "--operator", OPERATOR, "--title", "Test")

    def test_an_existing_manager_becomes_an_editor(self):
        self.set_up_host()
        self.level = 3
        self.assertEqual(self.share()[0], 0)
        self.assertEqual(self.level, 2)

    def test_any_level_but_editor_is_an_error(self):
        self.set_up_host()
        answers = sandbox_host.databricks
        for level in (1, 3):

            def wrong_level(*args, level=level, **kwargs):
                if args[1] == "put":
                    return {"user_id": OPERATOR, "level": level}
                return answers(*args, **kwargs)

            with self.subTest(level=level), mock.patch.object(sandbox_host, "databricks", wrong_level):
                self.assertEqual(self.share()[0], 1)

    def test_only_one_session_command_runs_at_a_time(self):
        self.set_up_host()
        with open(self.home / ".cloud-agent" / "session.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            code, err, _ = self.share()
        self.assertEqual(code, 1)
        self.assertIn("another session command", err)
        self.assertEqual(self.commands, [])

    def test_a_deleted_session_is_forgotten(self):
        self.set_up_host()
        self.share()
        self.assertEqual(self.run_main("delete-session", "conv_1")[0], 0)
        self.assertEqual(self.commands[-1][0][2:4], ["delete", "/api/2.0/omnigent/v1/sessions/conv_1"])
        self.assertFalse((self.home / ".cloud-agent" / "session-id").exists())
        self.commands.clear()
        self.assertEqual(self.run_main("delete-session", "../hosts")[0], 1)
        self.assertEqual(self.commands, [])

    def test_only_this_hosts_sessions_are_listed(self):
        self.set_up_host()
        self.sessions = [
            {"id": "conv_1", "title": "Ours", "host_id": "a" * 32},
            {"id": "conv_2", "title": "Other", "host_id": "b" * 32},
        ]
        with mock.patch("builtins.print") as output:
            self.assertEqual(self.run_main("sessions")[0], 0)
        output.assert_called_once_with("conv_1  Ours")

    def test_a_credential_that_would_break_the_profile_is_refused_unprinted(self):
        for sign_in, name in (("federation", "MODAL_IDENTITY_TOKEN"), ("secret", "DATABRICKS_CLIENT_SECRET")):
            with self.subTest(name=name):
                self.env |= {"SANDBOX_SIGN_IN": sign_in, name: "hunter2\nhunter3"}
                code, err, _ = self.run_main("run")
                self.assertEqual(code, 1)
                self.assertNotIn("hunter", err)

    def test_an_error_that_repeats_the_credential_is_logged_without_it(self):
        def refuse(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "bad token: modal-token")

        with mock.patch.object(self, "fake_run", refuse):
            code, err, _ = self.run_main("run")
        self.assertEqual(code, 1)
        self.assertIn("bad token: ***", err)


class TokenTest(unittest.TestCase):
    """The real `ug` wrapper and token(), with ug itself and databricks-sdk faked."""

    # Like the real SDK, it signs in with what the profile points at when it is called.
    SDK = """
import os, pathlib
class Config:
    def __init__(self, profile):
        assert profile == "sp-cloud-agents"
        assert not {"DATABRICKS_HOST", "DATABRICKS_CLIENT_SECRET", "MODAL_IDENTITY_TOKEN"} & set(os.environ)
    def authenticate(self):
        token = (pathlib.Path.home() / "current-token").read_text()
        if token.startswith("refused"):
            raise ValueError("invalid_client: " + token)
        return {"Authorization": "Bearer " + token}
"""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        opt = self.home / "opt"
        sdk = self.home / "sdk" / "databricks" / "sdk"
        for directory in (opt / "ug" / "bin", opt / "venv" / "bin", opt / "cloud-agent", sdk):
            directory.mkdir(parents=True)
        (sdk / "config.py").write_text(self.SDK)
        shutil.copy(SPIKE / "sandbox_host.py", opt / "cloud-agent")
        self.script(opt / "venv" / "bin" / "python", f'exec "{sys.executable}" "$@"')
        # ug runs the command, as `ug auth-token` does.
        self.script(opt / "ug" / "bin" / "ug", '[ "$1" = auth-token ] && exec $DATABRICKS_BEARER_COMMAND')
        wrapper = (SPIKE / "ug").read_text().replace("/opt/", f"{opt}/")
        self.script(self.home / "ug", wrapper.removeprefix("#!/bin/sh\n"))

    def script(self, path, body):
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def ug(self, current, **env):
        (self.home / "current-token").write_text(current)
        env |= {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "PYTHONPATH": str(self.home / "sdk")}
        return subprocess.run([self.home / "ug", "auth-token"], capture_output=True, text=True, env=env)

    def test_every_call_gets_the_current_token(self):
        # The environment has no bearer command, as in a session Omnigent starts.
        for current in ("first", "second"):
            result = self.ug(current)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, f"{current}\n", ""))

    def test_credentials_in_the_environment_are_not_used(self):
        result = self.ug("current", DATABRICKS_HOST=HOST, DATABRICKS_CLIENT_SECRET="x", MODAL_IDENTITY_TOKEN="x")
        self.assertEqual((result.returncode, result.stdout), (0, "current\n"))

    def test_a_refusal_fails_without_printing_the_credential(self):
        (self.home / ".databrickscfg").write_text("[sp-cloud-agents]\nclient_secret = hunter2\n")
        result = self.ug("refused hunter2")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(result.stderr, "error: no Databricks token: invalid_client: refused ***\n")


if __name__ == "__main__":
    unittest.main()
