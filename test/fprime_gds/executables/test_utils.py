import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fprime_gds.executables import utils


class TestFormatString(unittest.TestCase):

    def test_find_app_with_no_bin_dir_exits(self):
        path_with_no_bin = Path("")
        with self.assertRaises(SystemExit):
            utils.find_app(path_with_no_bin)

    def test_find_dict_with_no_dict_dir_exits(self):
        path_with_no_dict = Path("")
        with self.assertRaises(SystemExit):
            utils.find_app(path_with_no_dict)

    def test_run_wrapped_application_uses_supplied_cwd(self):
        cwd = Path("deployment") / "bin"
        child = mock.Mock(returncode=None)

        with mock.patch.object(utils.subprocess, "Popen", return_value=child) as popen:
            result = utils.run_wrapped_application(["app"], cwd=cwd)

        self.assertIs(result, child)
        popen.assert_called_once_with(
            ["app"], stdout=None, stderr=utils.subprocess.STDOUT, env=None, cwd=cwd
        )


@unittest.skipIf(sys.platform == "win32", "POSIX signals")
class TestTerminationSignals(unittest.TestCase):
    """A terminated process that registered a child for clean-up runs its atexit functions"""

    def run_script(self, setup, name):
        """Run a process that performs setup, registers a child, and receives the signal; return (code, atexit ran)"""
        with tempfile.TemporaryDirectory() as temporary_directory:
            marker = Path(temporary_directory) / "atexit-ran"
            ready = Path(temporary_directory) / "ready"
            script = (
                "import atexit, pathlib, signal, subprocess, sys, time\n"
                "from fprime_gds.executables import utils\n"
                f"atexit.register(lambda: pathlib.Path({str(marker)!r}).touch())\n"
                f"{setup}\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "utils.register_process_assassin(child)\n"
                f"pathlib.Path({str(ready)!r}).touch()\n"
                "time.sleep(5)\n"
            )
            process = subprocess.Popen([sys.executable, "-c", script])
            try:
                for _ in range(100):
                    if ready.exists():
                        break
                    self.assertIsNone(process.poll())
                    time.sleep(0.1)
                process.send_signal(getattr(signal, name))
                return process.wait(timeout=20), marker.exists()
            finally:
                process.kill()

    def test_termination_signal_runs_atexit(self):
        for name in ("SIGTERM", "SIGHUP"):
            with self.subTest(name):
                code, ran = self.run_script("pass", name)
                self.assertEqual(code, 128 + getattr(signal, name))
                self.assertTrue(ran)

    def test_handler_of_the_caller_is_kept(self):
        code, _ = self.run_script("signal.signal(signal.SIGTERM, lambda *_: sys.exit(7))", "SIGTERM")
        self.assertEqual(code, 7)

    def test_ignored_signal_stays_ignored(self):
        code, ran = self.run_script("signal.signal(signal.SIGHUP, signal.SIG_IGN)", "SIGHUP")
        self.assertEqual(code, 0)
        self.assertTrue(ran)

    def test_nothing_installed_outside_main_thread(self):
        with mock.patch.object(utils.signal, "signal") as install:
            thread = threading.Thread(target=utils.exit_on_termination_signals)
            thread.start()
            thread.join()
        install.assert_not_called()
