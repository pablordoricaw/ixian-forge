"""Tests for agents/modal-sandbox-host, with Modal and every command faked."""

import contextlib
import fcntl
import importlib.util
import io
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

SCRIPTS = Path(__file__).resolve().parent.parent / "agents" / "modal-sandbox-host"
HOST = "https://adb-1234567890123456.7.azuredatabricks.net"
CLIENT_ID = "00000000-0000-0000-0000-000000000000"
OPERATOR = "operator@example.com"
SECRET_VALUE = "hunter2"
HOST_ID = "a" * 32


def load(name):
    spec = importlib.util.spec_from_file_location(f"modal_sandbox_host_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launch = load("launch")
sandbox_host = load("sandbox_host")


class ModalError(Exception):
    pass


class NotFoundError(ModalError):
    pass


class AlreadyExistsError(ModalError):
    pass


class InvalidError(ModalError):
    pass


class AuthError(ModalError):
    pass


def sandbox_state(name="ready", reason=None, exit_code=None):
    return types.SimpleNamespace(
        state_name=name,
        termination_reason_name=reason,
        exit_code=exit_code,
        is_running=name == "ready",
        since=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def fake_process(code=0, output="", errors=""):
    process = mock.Mock()
    process.stdout.read.return_value = output
    process.stderr.read.return_value = errors
    process.wait.return_value = code
    return process


def fake_sandbox(*processes):
    """A running sandbox. Its commands end as given, the last one again and again; by default they work."""
    sandbox = mock.Mock()
    sandbox.status.return_value = sandbox_state()
    processes = list(processes) or [fake_process()]
    sandbox.exec.side_effect = lambda *args, **kwargs: processes.pop(0) if len(processes) > 1 else processes[0]
    return sandbox


def fake_modal(running=None):
    modal = mock.MagicMock()
    modal.exception = types.SimpleNamespace(
        Error=ModalError,
        NotFoundError=NotFoundError,
        AlreadyExistsError=AlreadyExistsError,
        InvalidError=InvalidError,
        AuthError=AuthError,
    )
    modal.Sandbox.create.return_value = fake_sandbox()
    if running is None:
        modal.Sandbox.from_name.side_effect = NotFoundError
    else:
        modal.Sandbox.from_name.return_value = running
    return modal


def fake_databricks(command, **kwargs):
    """The Operator's CLI profile for the workspace."""
    answers = {
        "auth": {"details": {"host": HOST + "/"}},
        "service-principals": [{"applicationId": CLIENT_ID}],
        "api": {"user_id": OPERATOR},
    }
    return subprocess.CompletedProcess(command, 0, json.dumps(answers[command[1]]), "")


class LaunchTest(unittest.TestCase):
    def setUp(self):
        # Waiting takes no time, but the clock moves on.
        self.clock = 0

        def sleep(seconds):
            self.clock += seconds

        for module, name, fake in ((launch.time, "sleep", sleep), (launch, "now", lambda: self.clock)):
            patch = mock.patch.object(module, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def run_launch(self, *argv, modal=None, run=fake_databricks):
        """Run launch.py; return its exit code, output and errors."""
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict("sys.modules", {"modal": modal}),
            mock.patch.object(launch.subprocess, "run", side_effect=run),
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
        self.assertEqual(options["timeout"], 4 * 60 * 60)
        self.assertEqual(options["cpu"], (2.0, 2.0))
        self.assertEqual(options["memory"], (4096, 4096))

    def test_nothing_of_the_operator_goes_into_the_sandbox(self):
        modal = fake_modal()
        self.run_launch("launch", modal=modal)
        env = modal.Sandbox.create.call_args.kwargs["env"]
        databricks = {"DATABRICKS_HOST", "DATABRICKS_CLIENT_ID"}
        sandbox = {"SANDBOX_HOST_ID", "SANDBOX_HOST_NAME", "SANDBOX_GITHUB_SECRET"}
        self.assertEqual(set(env), databricks | sandbox)
        self.assertNotIn(OPERATOR, json.dumps(env))

    def test_the_sandbox_gets_the_modal_secret(self):
        modal = fake_modal()
        code, _, _ = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 0)
        modal.Secret.from_name.assert_called_once_with(launch.SECRET, required_keys=[launch.SECRET_KEY])
        options = modal.Sandbox.create.call_args.kwargs
        self.assertEqual(options["secrets"], [modal.Secret.from_name.return_value])
        self.assertEqual(options["env"]["DATABRICKS_CLIENT_ID"], CLIENT_ID)

    def test_a_missing_modal_secret_stops_the_launch(self):
        modal = fake_modal()
        modal.Secret.from_name.return_value.hydrate.side_effect = NotFoundError
        code, _, err = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 1)
        self.assertIn("agents:sandbox:secret", err)
        modal.Sandbox.create.assert_not_called()

    def test_launching_again_starts_nothing_but_waits_for_the_host(self):
        sandbox = fake_sandbox(fake_process(1, errors="error: the Host is offline."), fake_process())
        modal = fake_modal(running=sandbox)
        code, out, _ = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 0)
        self.assertIn("already running", out)
        self.assertIn("Host online", out)
        self.assertEqual(sandbox.exec.call_count, 2)
        modal.Sandbox.create.assert_not_called()

    def test_losing_a_race_to_another_launch_is_not_an_error(self):
        sandbox = fake_sandbox()
        modal = fake_modal()
        modal.Sandbox.from_name.side_effect = [NotFoundError, sandbox]
        modal.Sandbox.create.side_effect = AlreadyExistsError
        code, out, _ = self.run_launch("launch", modal=modal)
        self.assertEqual(code, 0)
        self.assertIn("already running", out)
        sandbox.exec.assert_called_once()

    def launch_with(self, sandbox):
        modal = fake_modal()
        modal.Sandbox.create.return_value = sandbox
        return self.run_launch("launch", modal=modal)

    def test_launch_waits_until_the_host_is_online(self):
        not_yet = fake_process(1, errors="error: the Host is still being set up.\n")
        sandbox = fake_sandbox(not_yet, not_yet, fake_process(output="Host online."))
        sandbox.status.side_effect = [sandbox_state("scheduled"), *[sandbox_state()] * 3]
        code, out, err = self.launch_with(sandbox)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("0 s: the sandbox is scheduled\n", out)
        self.assertIn("20 s: the Host is still being set up.\n", out)
        self.assertTrue(out.endswith("Host online. Owner: sp-cloud-agents.\n"))
        for call in sandbox.exec.call_args_list:
            self.assertEqual(call.args, (*launch.IN_SANDBOX, "status"))
            self.assertEqual(call.kwargs["timeout"], launch.CHECK_TIMEOUT_S)

    def test_a_sandbox_that_stops_while_waiting_fails_the_launch_at_once(self):
        sandbox = fake_sandbox(fake_process(1, errors="error: the Host is still being set up."))
        sandbox.status.side_effect = [sandbox_state(), sandbox_state("terminated", "completed", 1)]
        code, _, err = self.launch_with(sandbox)
        self.assertEqual(code, 1)
        self.assertIn("terminated (completed, exit code 1)", err)
        self.assertIn("agents:sandbox:logs", err)
        self.assertNotIn("costing money", err)
        self.assertEqual(self.clock, launch.POLL_S)

    def test_a_launch_that_takes_too_long_says_why_and_what_still_costs_money(self):
        # Long enough for `ug configure` to use all its time.
        self.assertGreater(launch.ONLINE_TIMEOUT_S, sandbox_host.UG_CONFIGURE_TIMEOUT_S)
        code, _, err = self.launch_with(fake_sandbox(fake_process(1, errors="error: the Host is\noffline.")))
        self.assertEqual(code, 1)
        self.assertEqual(self.clock, launch.ONLINE_TIMEOUT_S)
        self.assertIn("the Host is offline.", err)
        self.assertIn("still running, and costing money", err)
        self.assertIn("agents:sandbox:stop", err)

    def test_a_check_that_fails_or_hangs_is_tried_again(self):
        sandbox = fake_sandbox()
        sandbox.exec.side_effect = [ModalError, ConnectionResetError, fake_process(-1), fake_process()]
        code, out, _ = self.launch_with(sandbox)
        self.assertEqual(code, 0)
        self.assertIn("ConnectionResetError", out)
        self.assertIn("exit code -1", out)

    def test_ctrl_c_while_waiting_says_what_is_left_running(self):
        sandbox = fake_sandbox()
        sandbox.exec.side_effect = KeyboardInterrupt
        code, _, err = self.launch_with(sandbox)
        self.assertEqual(code, 130)
        self.assertIn("costing money", err)
        self.assertIn("agents:sandbox:stop", err)

    def test_the_host_id_is_stable_and_what_omnigent_accepts(self):
        self.assertEqual(launch.host_id(HOST), launch.host_id(HOST))
        self.assertRegex(launch.host_id(HOST), r"^[0-9a-f]{32}$")

    def test_the_github_secret_is_passed_by_name(self):
        for argv, name in (([], launch.GITHUB_SECRET), (["--github-secret", "a.b.c-d"], "a.b.c-d")):
            modal = fake_modal()
            self.assertEqual(self.run_launch("launch", *argv, modal=modal)[0], 0)
            self.assertEqual(modal.Sandbox.create.call_args.kwargs["env"]["SANDBOX_GITHUB_SECRET"], name)
        for wrong in ("name", "a.b.c.d", "a.b.--help me"):
            with self.subTest(wrong=wrong), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    launch.parse(["launch", "--github-secret", wrong])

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

    def test_status_reports_the_sandbox_and_the_host(self):
        sandbox = fake_sandbox(fake_process(output="Host online.\n"))
        code, out, _ = self.run_launch("status", modal=fake_modal(running=sandbox))
        self.assertEqual(code, 0)
        self.assertIn("ready", out)
        self.assertIn("Host online.", out)

    def test_a_failure_in_the_sandbox_is_reported(self):
        sandbox = fake_sandbox(fake_process(1, errors="error: the Host is offline.\n"))
        code, _, err = self.run_launch("session", modal=fake_modal(running=sandbox))
        self.assertEqual((code, err), (1, "error: the Host is offline.\n"))
        self.assertIn(OPERATOR, sandbox.exec.call_args.args)

    def test_sessions_are_listed_and_deleted_in_the_sandbox(self):
        for argv in (["sessions"], ["delete-session", "conv_1"]):
            with self.subTest(argv=argv):
                sandbox = fake_sandbox()
                self.assertEqual(self.run_launch(*argv, modal=fake_modal(running=sandbox))[0], 0)
                sandbox.exec.assert_called_once_with(*launch.IN_SANDBOX, *argv, timeout=None)
                code, _, err = self.run_launch(*argv, modal=fake_modal())
                self.assertEqual(code, 1)
                self.assertIn("isn't running", err)

    def test_a_session_can_be_chosen_by_id(self):
        sandbox = fake_sandbox()
        self.assertEqual(self.run_launch("session", "--id", "conv_2", modal=fake_modal(running=sandbox))[0], 0)
        self.assertEqual(sandbox.exec.call_args.args[-2:], ("--id", "conv_2"))

    def test_stop_ends_the_sandbox_and_can_be_repeated(self):
        sandbox = mock.Mock()
        self.assertEqual(self.run_launch("stop", modal=fake_modal(running=sandbox))[0], 0)
        sandbox.terminate.assert_called_once_with(wait=True)
        self.assertEqual(self.run_launch("stop", modal=fake_modal())[0], 0)


class StuckLaunchTest(unittest.TestCase):
    """The wait's limit, on the real clock, with Modal calls that never come back."""

    def setUp(self):
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        for name, value in (("ONLINE_TIMEOUT_S", 0.5), ("CHECK_TIMEOUT_S", 0.2), ("POLL_S", 0.05)):
            patch = mock.patch.object(launch, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def stall(self, *args, **kwargs):
        self.release.wait(5)
        return ""

    def wait(self, sandbox):
        """Launch with it already running; return the exit code, output and errors, and how long it took."""
        out, err = io.StringIO(), io.StringIO()
        start = time.monotonic()
        with (
            mock.patch.dict("sys.modules", {"modal": fake_modal(running=sandbox)}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = launch.main(["launch"])
        return code, out.getvalue(), err.getvalue(), time.monotonic() - start

    def test_stalled_calls_do_not_outlast_the_limit(self):
        for stalled in ("status", "exec", "stdout.read", "stderr.read", "wait"):
            with self.subTest(stalled=stalled):
                process = fake_process()
                sandbox = fake_sandbox(process)
                call = getattr(sandbox, stalled, None) if stalled in ("status", "exec") else None
                if call is None:
                    call = process
                    for name in stalled.split("."):
                        call = getattr(call, name)
                call.side_effect = self.stall
                code, _, err, took = self.wait(sandbox)
                self.assertEqual(code, 1)
                self.assertLess(took, 2)
                self.assertIn("didn't answer", err)
                self.assertIn("still running, and costing money", err)
                self.assertIn("agents:sandbox:stop", err)

    def test_a_check_after_a_stalled_one_can_still_succeed(self):
        sandbox = fake_sandbox()
        answers = iter([self.stall, sandbox_state])
        sandbox.status.side_effect = lambda: next(answers)()
        code, out, _, _ = self.wait(sandbox)
        self.assertEqual(code, 0)
        self.assertIn("didn't answer", out)

    def test_success_after_the_limit_does_not_count(self):
        def slow():
            time.sleep(0.7)
            return sandbox_state()

        sandbox = fake_sandbox()
        sandbox.status.side_effect = slow
        with mock.patch.object(launch, "CHECK_TIMEOUT_S", 10):
            code, out, err, took = self.wait(sandbox)
        self.assertEqual(code, 1)
        self.assertNotIn("Host online", out)
        self.assertIn("costing money", err)
        self.assertLess(took, 0.7)

    def test_a_wait_that_takes_longer_than_asked_uses_up_the_limit(self):
        clock, asked = [0], []

        class SlowQueue(queue.SimpleQueue):
            def get(self, timeout):
                asked.append(timeout)
                clock[0] += 2  # the laptop was busy, or asleep
                raise queue.Empty

        with (
            mock.patch.object(launch.queue, "SimpleQueue", SlowQueue),
            mock.patch.object(launch, "now", lambda: clock[0], create=True),
        ):
            self.assertIn("didn't answer", launch.check_within(1, fake_modal(), fake_sandbox()))
            self.assertEqual((clock[0], asked), (2, [0.5]))
            # What is left is worked out again before each wait.
            clock[0], asked[:] = 0, []
            launch.check_within(4.25, fake_modal(), fake_sandbox())
            self.assertEqual((clock[0], asked), (6, [0.5, 0.5, 0.25]))

    def test_the_clock_counts_time_asleep(self):
        clocks = mock.Mock(spec=["CLOCK_BOOTTIME", "CLOCK_MONOTONIC", "clock_gettime"])
        with mock.patch.object(launch, "time", clocks):
            launch.now()
            clocks.clock_gettime.assert_called_once_with(clocks.CLOCK_BOOTTIME)
            del clocks.CLOCK_BOOTTIME  # macOS, where CLOCK_MONOTONIC does it
            launch.now()
            clocks.clock_gettime.assert_called_with(clocks.CLOCK_MONOTONIC)

    def test_an_answer_picked_up_after_the_limit_does_not_count(self):
        # The worker answers in time, but this process only gets to it at 601 s.
        clock = [0]

        def answer_then_sleep(seconds, modal, sandbox, check=launch.check_within):
            reason = check(5, modal, sandbox)
            clock[0] = 601
            return reason

        with (
            mock.patch.object(launch, "ONLINE_TIMEOUT_S", 600),
            mock.patch.object(launch, "check_within", answer_then_sleep),
            mock.patch.object(launch, "now", lambda: clock[0]),
        ):
            code, out, err, _ = self.wait(fake_sandbox())
        self.assertEqual(code, 1)
        self.assertNotIn("Host online", out)
        self.assertIn("only after", err)
        self.assertIn("costing money", err)

    # A Modal whose call hangs, and which would wait for that call when Python exits.
    MODAL = """
import atexit, threading, types
class Error(Exception): pass
exception = types.SimpleNamespace(Error=Error, **{
    name: type(name, (Error,), {}) for name in ("NotFoundError", "AlreadyExistsError", "InvalidError", "AuthError")})
def hang(*args, **kwargs):
    print("stuck", flush=True)
    threading.Event().wait()
class Sandbox:
    status = hang
    from_name = classmethod(lambda cls, *args, **kwargs: cls())
atexit.register(threading.Event().wait)
"""

    def start_stuck_process(self, **limits):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        (Path(temporary.name) / "modal.py").write_text(self.MODAL)
        code = f"import sys; sys.path[:0] = [{temporary.name!r}, {str(SCRIPTS)!r}]; import launch\n"
        code += "".join(f"launch.{name} = {value}\n" for name, value in limits.items())
        code += "sys.argv = ['launch.py', 'launch']; launch.run()"
        process = subprocess.Popen(
            [sys.executable, "-B", "-u", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def test_the_process_ends_at_the_limit_with_a_call_stuck(self):
        process = self.start_stuck_process(ONLINE_TIMEOUT_S=0.5)
        _, err = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 1)
        self.assertIn("costing money", err)
        self.assertNotIn("Traceback", err)

    def test_ctrl_c_ends_the_process_with_a_call_stuck(self):
        process = self.start_stuck_process()
        while process.stdout.readline() != "stuck\n":
            self.assertIsNone(process.poll())
        time.sleep(0.2)  # past the thread's start, into the wait for its answer
        process.send_signal(signal.SIGINT)
        _, err = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 130)
        self.assertIn("costing money", err)
        self.assertNotIn("Traceback", err)


class SecretTest(unittest.TestCase):
    """`secret`, with the account's CLI profile and Modal's Secrets faked."""

    def setUp(self):
        self.modal = fake_modal()
        self.stored = self.modal.Secret.from_name.return_value
        self.commands = []
        self.secrets = []
        self.created = (0, json.dumps({"id": "new-id", "secret": SECRET_VALUE}))
        self.delete_code = 0
        self.delete_error = None

    def fake_run(self, command, **kwargs):
        self.commands.append(command)
        code, output = 0, ""
        if command[1:4] == ["account", "service-principals", "list"]:
            output = json.dumps([{"id": "42", "applicationId": CLIENT_ID}])
        elif command[3] == "list":
            output = json.dumps(self.secrets)
        elif command[3] == "create":
            if isinstance(self.created, BaseException):
                raise self.created
            code, output = self.created
        elif command[3] == "delete":
            if self.delete_error:
                raise self.delete_error
            code = self.delete_code
        # The CLI could say anything on stderr, even the secret.
        return subprocess.CompletedProcess(command, code, output, SECRET_VALUE if code else "")

    def renew(self, *argv):
        """Run `secret`; return its exit code, output and errors, none of which may show the value."""
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict("sys.modules", {"modal": self.modal}),
            mock.patch.object(launch.subprocess, "run", side_effect=self.fake_run),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            try:
                code = launch.main(["secret", *argv])
            except BaseException:  # what Python would print, with every chained exception
                code = 1
                traceback.print_exc()
        self.assertNotIn(SECRET_VALUE, out.getvalue() + err.getvalue())
        self.assertNotIn(SECRET_VALUE, json.dumps(self.commands))
        return code, out.getvalue(), err.getvalue()

    def called(self, verb):
        return [command[4:-4] for command in self.commands if command[2:4] == ["service-principal-secrets", verb]]

    def assert_modal_secret_untouched(self):
        self.stored.update.assert_not_called()
        self.modal.Secret.objects.create.assert_not_called()
        self.modal.Secret.objects.delete.assert_not_called()

    def test_an_existing_modal_secret_is_replaced_in_place(self):
        code, out, err = self.renew()
        self.assertEqual((code, err), (0, ""))
        self.stored.update.assert_called_once_with({launch.SECRET_KEY: SECRET_VALUE})
        self.modal.Secret.objects.create.assert_not_called()
        self.modal.Secret.objects.delete.assert_not_called()
        self.assertEqual(self.called("delete"), [])
        self.assertIn("expires in 5 h", out)

    def test_the_first_one_is_created(self):
        self.stored.hydrate.side_effect = NotFoundError
        self.assertEqual(self.renew()[0], 0)
        self.modal.Secret.objects.create.assert_called_once_with(launch.SECRET, {launch.SECRET_KEY: SECRET_VALUE})

    def test_it_outlives_a_launch_of_as_many_hours_by_one(self):
        self.assertEqual(launch.parse(["secret"]).hours, launch.parse(["launch"]).hours)
        for argv, lifetime in (([], "18000s"), (["--hours", "24"], "90000s")):
            self.commands.clear()
            self.assertEqual(self.renew(*argv)[0], 0)
            self.assertEqual(self.called("create"), [["42", "--lifetime", lifetime]])
        for hours in ("0", "25"):
            with self.subTest(hours=hours), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    launch.parse(["secret", "--hours", hours])

    def test_it_signs_in_with_the_account_profile(self):
        self.renew()
        self.renew("--profile", "other")
        profiles = {command[command.index("-p") + 1] for command in self.commands}
        self.assertEqual(profiles, {"adb-pablordoricaw-account", "other"})

    def test_a_failed_create_leaves_the_modal_secret_alone_and_shows_no_output(self):
        whole = json.dumps({"id": "new-id", "secret": SECRET_VALUE})
        for created in (
            (1, ""),
            (1, whole),
            (0, f"not JSON: {SECRET_VALUE}"),
            (0, json.dumps(SECRET_VALUE)),
            (0, json.dumps([SECRET_VALUE])),
            (0, json.dumps({"secret": SECRET_VALUE})),
            (0, json.dumps({"id": SECRET_VALUE, "secret": SECRET_VALUE})),
            (0, json.dumps({"id": "new-id", "secret": {"value": SECRET_VALUE}})),
            (0, json.dumps({"id": "new-id", "value": SECRET_VALUE})),
        ):
            with self.subTest(created=created):
                self.commands.clear()
                self.created = created
                code, _, err = self.renew()
                self.assertEqual(code, 1)
                self.assertIn("The Modal Secret hasn't changed", err)
                self.assert_modal_secret_untouched()
                # One that was made after all is deleted, if the answer says which it is.
                self.assertEqual(self.called("delete"), [["42", "new-id"]] if "new-id" in created[1] else [])

    def test_a_failed_store_deletes_the_new_databricks_secret(self):
        for error in (ModalError(SECRET_VALUE), OSError(SECRET_VALUE), KeyboardInterrupt()):
            for exists in (True, False):
                with self.subTest(error=error, exists=exists):
                    self.commands.clear()
                    self.stored.hydrate.side_effect = None if exists else NotFoundError
                    self.stored.update.side_effect = self.modal.Secret.objects.create.side_effect = error
                    code, _, err = self.renew()
                    self.assertEqual(code, 1)
                    self.assertEqual(self.called("delete"), [["42", "new-id"]])
                    self.assertIn(type(error).__name__, err)
                    self.assertIn("The new Databricks secret was deleted again", err)

    def test_a_new_secret_that_cannot_be_deleted_is_reported(self):
        self.stored.update.side_effect = ModalError
        self.delete_code = 1
        code, _, err = self.renew()
        self.assertEqual(code, 1)
        self.assertIn("couldn't be deleted", err)
        self.assertIn("expires in 5 h", err)

    def test_an_undo_that_breaks_shows_neither_error(self):
        undo_errors = (
            PermissionError(SECRET_VALUE),
            KeyboardInterrupt(),
            FileNotFoundError(),
            ValueError(SECRET_VALUE),
        )
        for undo_error in undo_errors:
            for error in (ModalError(SECRET_VALUE), KeyboardInterrupt()):
                with self.subTest(undo_error=undo_error, error=error):
                    self.stored.update.side_effect = error
                    self.delete_error = undo_error
                    code, _, err = self.renew()
                    self.assertEqual(code, 1)
                    self.assertIn(f"in Modal failed ({type(error).__name__})", err)
                    self.assertIn("couldn't be deleted", err)
                    self.assertNotIn("Traceback", err)

    def test_an_undo_that_breaks_after_a_failed_create_is_reported_too(self):
        self.created = (1, json.dumps({"id": "new-id", "secret": SECRET_VALUE}))
        for undo_error in (PermissionError(SECRET_VALUE), KeyboardInterrupt()):
            with self.subTest(undo_error=undo_error):
                self.delete_error = undo_error
                code, _, err = self.renew()
                self.assertEqual(code, 1)
                self.assertIn("couldn't be deleted", err)
                self.assertNotIn("Traceback", err)

    def test_a_cli_that_cannot_run_is_an_error_without_details(self):
        for error in (PermissionError(SECRET_VALUE), OSError(SECRET_VALUE)):
            with self.subTest(error=error):
                self.created = error
                code, _, err = self.renew()
                self.assertEqual(code, 1)
                self.assertIn(f"couldn't run the Databricks CLI ({type(error).__name__})", err)
                self.assertNotIn("Traceback", err)
                self.assert_modal_secret_untouched()

    def test_output_that_is_not_text_is_not_shown(self):
        # The real subprocess: its decoding error would carry the whole output.
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        cli = Path(temporary.name) / "databricks"
        cli.write_text(f"#!/bin/sh\nprintf '{SECRET_VALUE}\\377'\n")
        cli.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{temporary.name}:/usr/bin:/bin"}):
            with self.assertRaises(launch.LaunchError) as caught:
                launch.create_databricks_secret("profile", "42", 5, 0)
        self.assertNotIn(SECRET_VALUE, "".join(traceback.format_exception(caught.exception)))
        self.assertIsNone(caught.exception.__context__)

    def test_without_a_modal_sign_in_no_databricks_secret_is_made(self):
        self.stored.hydrate.side_effect = AuthError
        code, _, err = self.renew()
        self.assertEqual(code, 1)
        self.assertIn("modal token new", err)
        self.assertEqual(self.commands, [])

    def test_ctrl_c_while_creating_is_explained(self):
        self.created = KeyboardInterrupt()
        code, _, err = self.renew()
        self.assertEqual(code, 130)
        self.assertIn("expires by itself", err)
        self.assert_modal_secret_untouched()

    def test_only_expired_databricks_secrets_are_deleted_and_first(self):
        now = datetime.now(timezone.utc)
        self.secrets = [
            {"id": "expired", "expire_time": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")},
            {"id": "expired-in-detail", "expire_time": (now - timedelta(days=1)).isoformat().replace("+00:00", "123Z")},
            {"id": "active", "expire_time": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")},
            {"id": "a-moment-ago", "expire_time": (now - timedelta(minutes=1)).isoformat()},
            {"id": "endless"},
            {"id": "unreadable", "expire_time": "soon"},
        ]
        code, out, _ = self.renew()
        self.assertEqual(code, 0)
        self.assertEqual(self.called("delete"), [["42", "expired"], ["42", "expired-in-detail"]])
        self.assertIn("Deleted 2 expired", out)
        verbs = [command[3] for command in self.commands if command[2] == "service-principal-secrets"]
        self.assertEqual(verbs, ["list", "delete", "delete", "create"])

    def test_an_expired_secret_that_stays_does_not_stop_the_renewal(self):
        self.secrets = [{"id": "expired", "expire_time": "2026-01-01T00:00:00Z"}]
        self.delete_code = 1
        code, _, err = self.renew()
        self.assertEqual(code, 0)
        self.assertIn("warning", err)
        self.stored.update.assert_called_once()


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
            "SANDBOX_HOST_ID": HOST_ID,
            "SANDBOX_HOST_NAME": "modal-sandbox-host",
            "DATABRICKS_CLIENT_SECRET": SECRET_VALUE,
        }
        self.commands = []
        self.me = CLIENT_ID
        self.owner = CLIENT_ID
        self.host_status = "online"
        self.own_log = "host-modal-sandbox.log"
        self.level = 0  # the Operator's grant on the session
        self.sessions = []  # newest first, as the server lists them
        self.page_size = 2
        self.create_answers = True
        self.configured = 0

    def fake_run(self, command, **kwargs):
        self.commands.append((command, kwargs))
        code, answer = 0, {}
        if command[0] == "ug":
            code = self.configured
        elif command[0] == "omni":
            created = f"conv_new{len(self.sessions)}"
            self.sessions.insert(0, {"id": created, "title": "Test", "host_id": HOST_ID, "archived": False})
            answer = {"session_id": created, "url": HOST, "message_queued": False}
            code = 0 if self.create_answers else 1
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
            deleted = command[3].rsplit("/", 1)[1]
            self.sessions = [each for each in self.sessions if each["id"] != deleted]
            answer = {"id": deleted, "object": "conversation.deleted", "deleted": True}
        elif "/v1/sessions?" in command[3]:
            answer = self.page(parse_qs(urlsplit(command[3]).query))
        return subprocess.CompletedProcess(command, code, json.dumps(answer), "")

    def page(self, query):
        """GET /v1/sessions as Omnigent 0.27.0 answers it, but with short pages."""
        self.assertEqual(query["visibility"], ["mine"])
        self.assertLessEqual(int(query["limit"][0]), 1000)
        rows = self.sessions
        if query.get("include_archived") != ["true"]:
            rows = [each for each in rows if not each.get("archived")]
        if query.get("kind") != ["any"]:
            rows = [each for each in rows if not each.get("parent_session_id")]
        if "after" in query:
            rows = rows[[each["id"] for each in rows].index(query["after"][0]) + 1 :]
        data = rows[: self.page_size]
        return {"data": data, "last_id": data[-1]["id"] if data else None, "has_more": len(rows) > len(data)}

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

    def set_up_host(self, *events):
        """What `run` leaves behind, and what `omni host` then logs. By default it connects."""
        code, _, execute = self.run_main("run")
        self.assertEqual(code, 0)
        # Without a name for its log, `omni host` makes one with the time in it.
        own = execute.call_args.args[2].get("OMNIGENT_PROCESS_LOG_FILE", "host-20260101-000000-000000.log")
        self.own_log = Path(own).name
        self.commands.clear()
        self.log(*events or ["Host tunnel connected"])

    def log(self, *events, name=None):
        """Add lines to a host log, by default the Host's own, as Omnigent 0.27.0 writes them."""
        path = self.home / ".omnigent" / "logs" / "host" / (name or self.own_log)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as file:
            for event in events:
                file.write(f"INFO  01-01 00:00:00.000 host.connect         _connect_and_serve | {event}\n")

    def test_run_becomes_a_non_interactive_host_without_credentials_in_its_environment(self):
        code, _, execute = self.run_main("run")
        self.assertEqual(code, 0)
        _, command, env = execute.call_args.args
        self.assertEqual(command[:4], ["omni", "host", "--server", f"{HOST}/api/2.0/omnigent"])
        self.assertIn("--non-interactive", command)
        self.assertEqual(
            env,
            {
                "PATH": "/bin",
                "HOME": str(self.home),
                "DATABRICKS_CONFIG_PROFILE": sandbox_host.PROFILE,
                "OMNIGENT_PROCESS_LOG_FILE": str(self.home / ".omnigent/logs/host/host-modal-sandbox.log"),
            },
        )

    def test_the_secret_goes_into_a_private_oauth_profile(self):
        self.assertEqual(self.run_main("run")[0], 0)
        profile = self.home / ".databrickscfg"
        self.assertIn("auth_type = oauth-m2m", profile.read_text())
        self.assertIn(f"client_secret = {SECRET_VALUE}", profile.read_text())
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)

    def test_a_missing_credential_stops_the_host(self):
        del self.env["DATABRICKS_CLIENT_SECRET"]
        code, err, execute = self.run_main("run")
        self.assertEqual(code, 1)
        self.assertIn("DATABRICKS_CLIENT_SECRET", err)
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

    def test_the_github_secrets_name_is_kept_but_the_secret_is_not_read(self):
        self.env["SANDBOX_GITHUB_SECRET"] = "a.b.c"
        code, _, execute = self.run_main("run")
        self.assertEqual(code, 0)
        self.assertEqual(sandbox_host.github_secret_file(self.home).read_text(), "a.b.c\n")
        self.assertFalse([command for command, _ in self.commands if "secrets-uc" in command])
        self.assertNotIn("SANDBOX_GITHUB_SECRET", execute.call_args.args[2])

    def test_status_needs_the_service_principal_to_own_an_online_host(self):
        self.set_up_host()
        self.assertEqual(self.run_main("status")[0], 0)
        self.host_status = "offline"
        self.assertEqual(self.run_main("status")[0], 1)
        self.host_status, self.owner = "online", OPERATOR
        self.assertEqual(self.run_main("status")[0], 1)

    def assert_not_connected(self):
        self.assertEqual((self.host_status, self.owner), ("online", CLIENT_ID))  # says the server
        code, err, _ = self.run_main("status")
        self.assertEqual((code, err), (1, "error: this sandbox's Host isn't connected to the server.\n"))
        self.assertEqual(self.share()[0], 1)
        self.assertEqual(self.created(), [])

    def test_the_replaced_sandboxs_host_does_not_count_as_online(self):
        # For up to 90 s the server still shows the old sandbox's Host as online.
        self.assertEqual(self.run_main("run")[0], 0)  # setup done, `omni host` started, no log yet
        self.assert_not_connected()
        self.log("Server: ...", "Refused: Host tunnel connected, or so it says")
        self.assert_not_connected()
        self.log("Host tunnel connected")
        self.assertEqual(self.run_main("status")[0], 0)

    def test_a_host_that_lost_its_connection_counts_again_once_it_is_back(self):
        self.set_up_host("Host tunnel connected", "Host tunnel disconnected")
        self.assert_not_connected()
        self.log("Host tunnel disconnected: closed. Reconnecting in 1.0s")
        self.assert_not_connected()
        self.log("Host tunnel connected", "something else")
        self.assertEqual(self.run_main("status")[0], 0)

    def test_another_omni_host_in_the_sandbox_does_not_matter(self):
        # The agent can start one, and its log is newer.
        other = "host-20990101-000000-000000.log"
        self.set_up_host()
        self.log("Refused: a host is already running", name=other)
        self.assertEqual(self.run_main("status")[0], 0)
        self.assertEqual(self.share()[0], 0)

        self.log("Host tunnel disconnected")
        self.log("Host tunnel connected", name=other)
        code, err, _ = self.run_main("status")
        self.assertEqual((code, err), (1, "error: this sandbox's Host isn't connected to the server.\n"))

    def test_omni_host_gets_a_private_log_that_starts_empty(self):
        self.log("Host tunnel connected")
        _, _, execute = self.run_main("run")
        log = Path(execute.call_args.args[2]["OMNIGENT_PROCESS_LOG_FILE"])
        self.assertEqual(log, self.home / ".omnigent" / "logs" / "host" / "host-modal-sandbox.log")
        self.assertEqual((log.read_text(), log.stat().st_mode & 0o777), ("", 0o600))
        # Only `omni host` gets it: anything else that wrote there would confuse the check.
        for _, options in self.commands:
            self.assertNotIn("OMNIGENT_PROCESS_LOG_FILE", options["env"])

    def test_a_connection_the_server_drops_during_the_check_does_not_count(self):
        self.set_up_host()
        answers = sandbox_host.databricks
        for events in (["Host tunnel disconnected"], ["Host tunnel connected"]):

            def drop(*args, events=events, **kwargs):
                if "/v1/hosts/" in args[-1]:
                    self.log(*events)
                return answers(*args, **kwargs)

            with self.subTest(events=events), mock.patch.object(sandbox_host, "databricks", drop):
                self.assertEqual(self.run_main("status")[0], 1)

    def share(self, *argv):
        return self.run_main("session", "--operator", OPERATOR, "--title", "Test", *argv)

    def created(self):
        return [command for command, _ in self.commands if command[0] == "omni"]

    def grants(self):
        """The sessions shared, in order."""
        shared = [command for command, _ in self.commands if command[:3] == ["databricks", "api", "put"]]
        for command in shared:
            body = json.loads(command[command.index("--json") + 1])
            self.assertEqual(body, {"user_id": OPERATOR, "level": 2})
        return [command[3].split("/")[-2] for command in shared]

    def one(self, session_id, **fields):
        return {"id": session_id, "title": "Test", "host_id": HOST_ID, "archived": False, **fields}

    def test_the_session_is_created_once_and_shared_as_an_editor(self):
        self.set_up_host()
        for _ in range(2):
            self.assertEqual(self.share()[0], 0)
        self.assertEqual(len(self.created()), 1)
        self.assertIn(HOST_ID, self.created()[0])
        self.assertEqual(self.grants(), ["conv_new0", "conv_new0"])

    def test_a_replacement_sandbox_shares_the_standing_session(self):
        self.set_up_host()  # with an empty disk
        self.sessions = [self.one("conv_other", host_id="b" * 32), self.one("conv_1")]
        self.assertEqual(self.share()[0], 0)
        self.assertEqual(self.created(), [])
        self.assertEqual(self.grants(), ["conv_1"])

    def test_archived_and_sub_agent_sessions_are_not_the_standing_one(self):
        self.set_up_host()
        self.sessions = [self.one("conv_1", archived=True), self.one("conv_2", parent_session_id="conv_1")]
        self.assertEqual(self.share()[0], 0)
        self.assertEqual(self.grants(), ["conv_new2"])
        self.assertEqual(self.share()[0], 0)
        self.assertEqual(self.grants(), ["conv_new2", "conv_new2"])

    def test_with_several_sessions_the_operator_chooses(self):
        self.set_up_host()
        self.sessions = [self.one("conv_1"), self.one("conv_2"), self.one("conv_3", archived=True)]
        code, err, _ = self.share()
        self.assertEqual(code, 1)
        self.assertIn("conv_1  Test\nconv_2  Test\n", err)
        self.assertNotIn("conv_3", err)
        self.assertIn("agents:sandbox:session -- --id", err)
        self.assertEqual(self.created() + self.grants(), [])

        self.assertEqual(self.share("--id", "conv_2")[0], 0)
        self.assertEqual(self.grants(), ["conv_2"])
        for wrong in ("conv_3", "conv_unknown"):
            self.assertEqual(self.share("--id", wrong)[0], 1)
        self.assertEqual(self.created() + self.grants(), ["conv_2"])

    def test_a_session_from_an_interrupted_create_is_used(self):
        self.set_up_host()
        self.create_answers = False  # but the server did create it
        code, err, _ = self.share()
        self.assertEqual(code, 1)
        self.assertIn("running this again uses it", err)
        self.assertEqual(self.share()[0], 0)
        self.assertEqual(len(self.created()), 1)
        self.assertEqual(self.grants(), ["conv_new0"])

    def test_a_standing_session_beyond_the_first_page_is_found(self):
        self.set_up_host()
        self.sessions = [self.one(f"conv_{n}", host_id="b" * 32) for n in range(5)] + [self.one("conv_ours")]
        self.assertEqual(self.share()[0], 0)
        self.assertEqual(self.created(), [])
        self.assertEqual(self.grants(), ["conv_ours"])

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
        (self.home / ".cloud-agent").mkdir()
        with open(self.home / ".cloud-agent" / "session.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            code, err, _ = self.share()
        self.assertEqual(code, 1)
        self.assertIn("another session command", err)
        self.assertEqual(self.commands, [])

    def test_a_session_is_deleted_by_its_id(self):
        self.set_up_host()
        self.assertEqual(self.run_main("delete-session", "conv_1")[0], 0)
        self.assertEqual(self.commands[-1][0][2:4], ["delete", "/api/2.0/omnigent/v1/sessions/conv_1"])
        self.commands.clear()
        self.assertEqual(self.run_main("delete-session", "../hosts")[0], 1)
        self.assertEqual(self.commands, [])

    def test_all_of_this_hosts_sessions_are_listed_over_several_pages(self):
        self.set_up_host()
        self.sessions = [
            self.one("conv_1", title="Ours"),
            self.one("conv_2", host_id="b" * 32),
            self.one("conv_3", host_id="b" * 32),
            self.one("conv_4", host_id="b" * 32),
            self.one("conv_5", archived=True),
            self.one("conv_6", title=None, parent_session_id="conv_1"),
        ]
        with mock.patch("builtins.print") as output:
            self.assertEqual(self.run_main("sessions")[0], 0)
        lines = ["conv_1  Ours", "conv_5  Test (archived)", "conv_6  (no title) (sub-agent)"]
        self.assertEqual([call.args[0] for call in output.call_args_list], lines)
        cursors = [parse_qs(urlsplit(command[3]).query).get("after") for command, _ in self.commands]
        self.assertEqual(cursors, [None, ["conv_2"], ["conv_4"]])

    def test_an_incomplete_list_is_an_error_and_creates_nothing(self):
        self.set_up_host()
        stuck = {"data": [], "last_id": "conv_1", "has_more": True}
        for answer in (stuck, stuck | {"last_id": None}, {"error": "no"}, []):
            with self.subTest(answer=answer), mock.patch.object(self, "page", lambda query, answer=answer: answer):
                self.assertEqual(self.run_main("sessions")[0], 1)
                self.assertEqual(self.share()[0], 1)
        self.assertEqual(self.created(), [])

    def test_a_secret_that_would_break_the_profile_is_refused_unprinted(self):
        self.env["DATABRICKS_CLIENT_SECRET"] = "hunter2\nhunter3"
        code, err, _ = self.run_main("run")
        self.assertEqual(code, 1)
        self.assertNotIn("hunter", err)

    def test_an_error_that_repeats_the_credential_is_logged_without_it(self):
        def refuse(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", f"bad secret: {SECRET_VALUE}")

        with mock.patch.object(self, "fake_run", refuse):
            code, err, _ = self.run_main("run")
        self.assertEqual(code, 1)
        self.assertIn("bad secret: ***", err)


class TokenTest(unittest.TestCase):
    """The real `ug` wrapper and token(), with ug itself and databricks-sdk faked."""

    # Like the real SDK, it signs in with what the profile points at when it is called.
    SDK = """
import os, pathlib
class Config:
    def __init__(self, profile):
        assert profile == "sp-cloud-agents"
        assert not {"DATABRICKS_HOST", "DATABRICKS_CLIENT_SECRET"} & set(os.environ)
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
        shutil.copy(SCRIPTS / "sandbox_host.py", opt / "cloud-agent")
        self.script(opt / "venv" / "bin" / "python", f'exec "{sys.executable}" "$@"')
        # ug runs the command, as `ug auth-token` does.
        self.script(opt / "ug" / "bin" / "ug", '[ "$1" = auth-token ] && exec $DATABRICKS_BEARER_COMMAND')
        wrapper = (SCRIPTS / "ug").read_text().replace("/opt/", f"{opt}/")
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
        result = self.ug("current", DATABRICKS_HOST=HOST, DATABRICKS_CLIENT_SECRET="x")
        self.assertEqual((result.returncode, result.stdout), (0, "current\n"))

    def test_a_refusal_fails_without_printing_the_credential(self):
        (self.home / ".databrickscfg").write_text("[sp-cloud-agents]\nclient_secret = hunter2\n")
        result = self.ug("refused hunter2")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(result.stderr, "error: no Databricks token: invalid_client: refused ***\n")


class GitHubAccessTest(unittest.TestCase):
    """The real gh wrapper and github_access.py, with the Databricks CLI and gh faked."""

    # In two parts, so that secret scanners don't take it for a real one.
    TOKEN = "github_" + "pat_hunter2"
    # Both fakes record how they were called. The CLI answers with what the test put in `answer`.
    CLI = """printf '%s\\n' "$*" >> "$HOME/calls"
[ -f "$HOME/refuse" ] && { cat "$HOME/refuse" >&2; exit 1; }
cat "$HOME/answer"
"""
    GH = """printf 'gh %s\\n' "$*" >> "$HOME/calls"
printf '%s' "$GH_TOKEN" > "$HOME/seen"
"""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.opt = self.home / "opt"
        for directory in ("venv/bin", "gh/bin", "cloud-agent"):
            (self.opt / directory).mkdir(parents=True)
        (self.home / "bin").mkdir()
        self.script(self.opt / "venv" / "bin" / "python", f'exec "{sys.executable}" -B "$@"')
        self.script(self.opt / "gh" / "bin" / "gh", self.GH)
        self.script(self.home / "bin" / "databricks", self.CLI)
        shutil.copy(SCRIPTS / "sandbox_host.py", self.opt / "cloud-agent")
        for name, to in (("github_access.py", self.opt / "cloud-agent" / "github_access.py"), ("gh", self.home / "gh")):
            to.write_text((SCRIPTS / name).read_text().replace("/opt/", f"{self.opt}/"))
            to.chmod(0o755)
        name = sandbox_host.github_secret_file(self.home)
        name.parent.mkdir()
        name.write_text("a.b.c\n")
        self.answer(effective_value=self.TOKEN)

    def script(self, path, body):
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def answer(self, **secret):
        (self.home / "answer").write_text(json.dumps({"full_name": "a.b.c", **secret}))

    def execute(self, *command, stdin=""):
        # What Codex gives its commands: no DATABRICKS_CONFIG_PROFILE.
        env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin"}
        return subprocess.run(command, input=stdin, capture_output=True, text=True, env=env)

    def credential(self, operation="get", protocol="https", host="github.com"):
        helper = [self.opt / "venv" / "bin" / "python", self.opt / "cloud-agent" / "github_access.py", "credential"]
        return self.execute(*helper, operation, stdin=f"protocol={protocol}\nhost={host}\n\n")

    def calls(self):
        calls = self.home / "calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def test_git_gets_the_token_over_the_credential_protocol(self):
        result = self.credential()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, f"username=x-access-token\npassword={self.TOKEN}\n")
        self.assertEqual(self.calls(), ["secrets-uc get-secret a.b.c --include-value -p sp-cloud-agents -o json"])

    def test_other_hosts_and_http_get_nothing(self):
        wrong = [("http", "github.com"), ("https", "example.com"), ("https", "github.com.example.com")]
        wrong += [("https", "gist.github.com"), ("https", "github.com:8443"), ("ssh", "github.com"), ("", "")]
        for protocol, host in wrong:
            with self.subTest(protocol=protocol, host=host):
                result = self.credential(protocol=protocol, host=host)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.calls(), [])

    def test_git_storing_or_erasing_does_nothing(self):
        for operation in ("store", "erase"):
            result = self.credential(operation)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.calls(), [])

    def test_a_trailing_newline_in_the_secret_is_dropped(self):
        for ending in ("\n", "\r\n"):
            self.answer(effective_value=self.TOKEN + ending)
            self.assertIn(f"password={self.TOKEN}\n", self.credential().stdout)

    def test_gh_gets_the_token_only_in_its_environment(self):
        result = self.execute(self.home / "gh", "pr", "create", "--title", "two words")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual((self.home / "seen").read_text(), self.TOKEN)
        self.assertEqual(self.calls()[-1], "gh pr create --title two words")

    def test_ghs_help_and_version_need_no_token(self):
        for arguments in (["auth", "token", "--help"], ["--version"]):
            self.assertEqual(self.execute(self.home / "gh", *arguments).returncode, 0)
            self.assertEqual((self.home / "seen").read_text(), "")
        self.assertEqual(self.calls(), ["gh auth token --help", "gh --version"])

    def test_the_token_reaches_no_argument_or_file(self):
        self.credential()
        self.execute(self.home / "gh", "pr", "list")
        holding = {path.name for path in self.home.rglob("*") if path.is_file() and self.TOKEN in path.read_text()}
        # The two files are the fakes' own: the stored secret, and what gh saw.
        self.assertEqual(holding, {"answer", "seen"})

    def test_every_use_fetches_the_current_token(self):
        self.credential()
        self.answer(effective_value="replaced")
        self.assertIn("password=replaced\n", self.credential().stdout)

    def test_a_refused_secret_is_a_clear_error_and_git_does_not_prompt(self):
        (self.home / "refuse").write_text("Error: PERMISSION_DENIED")
        git = self.credential()
        self.assertEqual((git.returncode, git.stdout), (1, "quit=1\n"))
        gh = self.execute(self.home / "gh", "pr", "list")
        self.assertEqual((gh.returncode, gh.stdout), (1, ""))
        for error in (git.stderr, gh.stderr):
            self.assertIn("a.b.c", error)
            self.assertIn("READ SECRET", error)
            self.assertIn("PERMISSION_DENIED", error)
        self.assertFalse((self.home / "seen").exists())

    def test_a_secret_that_is_not_a_token_is_refused_unprinted(self):
        for secret in ({}, {"effective_value": ""}, {"effective_value": f"{self.TOKEN}\nhost=example.com"}):
            with self.subTest(secret=secret):
                self.answer(**secret)
                result = self.credential()
                self.assertEqual((result.returncode, result.stdout), (1, "quit=1\n"))
                self.assertNotIn("hunter2", result.stderr)
        (self.home / "answer").write_text(f"not JSON: {self.TOKEN}")
        result = self.credential()
        self.assertEqual((result.returncode, result.stdout), (1, "quit=1\n"))
        self.assertNotIn("hunter2", result.stderr)

    def test_an_error_that_repeats_a_token_is_shown_without_it(self):
        tokens = [self.TOKEN, *("gh" + kind + "_hunter2" for kind in "pousr")]
        (self.home / "refuse").write_text(f"Error: PERMISSION_DENIED for {' '.join(tokens)}, ask the owner")
        git, gh = self.credential(), self.execute(self.home / "gh", "pr", "list")
        self.assertEqual((git.returncode, git.stdout), (1, "quit=1\n"))
        self.assertEqual((gh.returncode, gh.stdout), (1, ""))
        for error in (git.stderr, gh.stderr):
            self.assertNotIn("hunter2", error)
            self.assertIn("PERMISSION_DENIED for github_pat_*** ghp_***", error)
            self.assertIn(", ask the owner", error)

    def test_a_malformed_response_is_a_clear_error_for_git_and_gh(self):
        shapes = [None, [self.TOKEN], self.TOKEN, 1]
        shapes += [{"effective_value": value} for value in (None, 1, [self.TOKEN], {"value": self.TOKEN})]
        for shape in shapes:
            with self.subTest(shape=shape):
                (self.home / "answer").write_text(json.dumps(shape))
                git, gh = self.credential(), self.execute(self.home / "gh", "pr", "list")
                self.assertEqual((git.returncode, git.stdout), (1, "quit=1\n"))
                self.assertEqual((gh.returncode, gh.stdout), (1, ""))
                for error in (git.stderr, gh.stderr):
                    self.assertEqual(error, "error: a.b.c is empty or doesn't hold a GitHub token.\n")
        self.assertFalse((self.home / "seen").exists())

    def test_a_read_that_hangs_is_a_clear_error_for_git_and_gh(self):
        with mock.patch.dict("sys.modules", {"sandbox_host": sandbox_host}):
            access = load("github_access")
        hang = subprocess.TimeoutExpired("databricks", access.TIMEOUT_S, output=self.TOKEN, stderr=self.TOKEN)
        for argv, answer in ((["credential", "get"], "quit=1\n"), (["gh", "pr", "list"], "")):
            out, err = io.StringIO(), io.StringIO()
            with (
                self.subTest(argv=argv),
                mock.patch.dict(os.environ, {"HOME": str(self.home)}),
                mock.patch.object(sandbox_host.subprocess, "run", side_effect=hang) as run,
                mock.patch.object(access.os, "execve") as execute,
                mock.patch("sys.stdin", io.StringIO("protocol=https\nhost=github.com\n\n")),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(err),
            ):
                self.assertEqual(access.main(argv), 1)
                self.assertEqual(run.call_args.kwargs["timeout"], access.TIMEOUT_S)
                self.assertEqual(out.getvalue(), answer)
                self.assertIn("took over 30 s", err.getvalue())
                self.assertNotIn("hunter2", err.getvalue())
                execute.assert_not_called()

    def test_a_sandbox_without_a_secrets_name_says_so(self):
        sandbox_host.github_secret_file(self.home).unlink()
        result = self.credential()
        self.assertEqual(result.returncode, 1)
        self.assertIn("without a GitHub secret's name", result.stderr)


if __name__ == "__main__":
    unittest.main()
