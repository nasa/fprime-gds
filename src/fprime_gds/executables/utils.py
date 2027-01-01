"""
fprime_gds.executables.utils:

Utility functions to enable the executables package to function seamlessly.
"""

import atexit
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from fprime.fbuild.settings import (
    FprimeLocationUnknownException,
    FprimeSettingsException,
    IniSettings,
)

# Python 2.7 compatibility, adding in missing error type
try:
    InterruptedError
except NameError:

    class InterruptedError(Exception):
        pass


class ProcessNotStableException(Exception):
    """Process did not start up stably. Thus there was a problem."""

    def __init__(self, name, code, lifespan):
        """Constructor to help with messages"""
        super().__init__(
            f"{name} stopped with code {code} sooner than {lifespan} seconds"
        )


class AppWrapperException(Exception):
    """
    An exception occurred while tying to start the app wrapper. This will encapsulate that message.
    """


def exit_on_termination_signals():
    """Exit through the interpreter on SIGTERM and SIGHUP

    Functions registered atexit do not run when a signal's default action ends the interpreter, so a terminated
    launcher would leave its child processes behind. Exiting from a handler runs them. A signal whose handling was
    already changed (a handler of the caller, SIGHUP ignored by nohup) is left as it is, and nothing is installed
    outside of the main thread, where Python does not allow it.
    """

    def handler(signum, _frame):
        sys.exit(128 + signum)

    if threading.current_thread() is not threading.main_thread():
        return
    for name in ("SIGTERM", "SIGHUP"):
        signum = getattr(signal, name, None)
        if signum is not None and signal.getsignal(signum) == signal.SIG_DFL:
            signal.signal(signum, handler)


def register_process_assassin(process, log=None):
    """
    Register an assassin that will kill the a given child process when an exit of the current python process has been
    reached. This will effectively clean up children and (optionally) their log files.

    :param process: the process to kill.
    :param log: a paired log file to kill as well.
    """

    def assassin():
        """
        Kill process and ensure that it is really really dead.
        Note: enclosing the locals in the closure, allows this function to operate independently.
        """
        # First attempt to kill the process uses SIGINT/SIGTERM giving the process a bit to wrap up its affairs.
        # This code allows for both pexpect and subprocess processes.
        try:
            if hasattr(process, "terminate"):
                process.terminate()
            else:
                process.kill(signal.SIGINT)
            time.sleep(1)
        except (KeyboardInterrupt, OSError, InterruptedError):
            pass
        # Second attempt is to terminate with extreme prejudice. No process will survive this, ensuring that it is
        # really, really dead. Supports both pexpect and subprocess.
        try:
            if hasattr(process, "terminate"):
                process.kill()
            else:
                process.kill(signal.SIGKILL)
        except (KeyboardInterrupt, OSError, InterruptedError):
            pass
        # Might as well close the log file because dead men tell no tales.
        try:
            if log is not None:
                log.close()
        except (KeyboardInterrupt, OSError, InterruptedError):
            pass

    atexit.register(assassin)
    exit_on_termination_signals()


def run_wrapped_application(
    arguments, logfile=None, env=None, launch_time=None, cwd=None
):
    """
    Run an application and ensure that it is logged immediately to the logfile. This will allow the application to have
    up-to-date logs. This is a wrapper for pexpect to ensure that the application runs and log effectively. It has been
    converted to a function to remove superfluous processes.

    :param arguments: arguments with the first being the executable.
    :param logfile: (optional) path to logfile to log to. Will overwrite.
    :param env: (optional) environment for the subprocess
    :param launch_time: (optional) time to wait before declaring the process stable
    :param cwd: (optional) working directory to run the process from.
    :return: child process should it be needed.
    """
    # Write out run information for the calling user
    print(f"[INFO] Running Application: {arguments[0]}")
    # Attempt to open a log file
    file_handler = None
    try:
        if logfile is not None:
            print(f"[INFO] Log File: {logfile}")
            file_handler = open(logfile, "wb", 0)
    except OSError as exc:
        msg = f"Failed to open: {logfile} with error {str(exc)}."
        raise AppWrapperException(msg)
    # Spawn the process. Uses pexpect, as this will force the process to output data immediately, rather than buffering
    # the output. That way the log file is fully up-to-date.
    try:
        child = subprocess.Popen(
            arguments, stdout=file_handler, stderr=subprocess.STDOUT, env=env, cwd=cwd
        )
        register_process_assassin(child, file_handler)
        # If launch time is specified, then wait for it to be stable
        if launch_time is not None:
            time.sleep(launch_time)
            child.poll()
            if child.returncode is not None and child.returncode != 0:
                raise ProcessNotStableException(
                    arguments[0], child.returncode, launch_time
                )
        return child
    except Exception as exc:
        argument_strings = [str(argument) for argument in arguments]
        message = f"Failed to run application: {' '.join(argument_strings)}. Error: {exc}"
        raise AppWrapperException(message)


# First arguments of register_fprime_deployment that are directives rather than the deployment's name
DEPLOYMENT_DIRECTIVES = {
    "SOURCES", "HEADERS", "DEPENDS", "AUTOCODER_INPUTS", "LINK_DEPENDS", "EXCLUDE_FROM_ALL",
    "REQUIRES_IMPLEMENTATIONS", "CHOOSES_IMPLEMENTATIONS",
}


def find_settings(path: Path) -> Path:
    """
    Finds the settings file by recursing parent to parent until a matching file is found.
    """
    needle = Path("settings.ini")
    while path != path.parent:
        if (path / needle).is_file():
            return path / needle
        path = path.parent
    raise FprimeLocationUnknownException()


def get_artifacts_root() -> Path:
    try:
        ini_file = find_settings(Path.cwd())
        ini_settings = IniSettings.load(ini_file)
    except FprimeLocationUnknownException:
        print(
            "[ERROR] Not in fprime project and no deployment path provided, unable to find dictionary and/or app",
            file=sys.stderr,
        )
        sys.exit(-1)
    except FprimeSettingsException as e:
        print("[ERROR]", e, file=sys.stderr)
        sys.exit(-1)
    assert (
        "install_destination" in ini_settings
    ), "install_destination not in settings.ini"
    print(
        f"""[INFO] Autodetected artifacts root '{ini_settings["install_destination"]}' from project settings.ini file."""
    )
    return ini_settings["install_destination"]


def get_deployment_names(directory: Path) -> list:
    """Names the F prime build may give to a deployment registered in directory, most specific first

    A deployment is named by its first register_fprime_deployment argument, otherwise after its path below the nearest
    build root (settings.ini directory, project_root, library_locations, framework_path) with "/" replaced by "_". The
    directory's own name is tried last. An explicit name that is not a literal gives no names: it cannot be known.
    """
    cmake_file = directory / "CMakeLists.txt"
    text = cmake_file.read_text(errors="ignore") if cmake_file.is_file() else ""
    explicit = re.search(r"^[ \t]*register_fprime_deployment\s*\(\s*([^\s()]+)", text, re.MULTILINE)
    if explicit and explicit.group(1) not in DEPLOYMENT_DIRECTIVES:
        name = explicit.group(1).strip('"')
        return [] if "$" in name else [name]
    names = []
    try:
        settings_file = find_settings(directory)
        settings = IniSettings.load(settings_file)
        roots = [settings_file.parent, settings.get("project_root"), settings.get("framework_path")]
        roots += settings.get("library_locations") or []
        relatives = [
            directory.resolve().relative_to(Path(root).resolve()).parts for root in roots if root is not None
            and Path(root).resolve() in directory.resolve().parents
        ]
        if relatives:
            names.append("_".join(min(relatives, key=len)))
    except (FprimeLocationUnknownException, FprimeSettingsException):
        pass
    return names + [name for name in [directory.name] if name not in names]


def find_app(root: Path) -> Path:
    bin_dir = root / "bin"

    if not bin_dir.exists():
        print(f"[ERROR] binary location {bin_dir} does not exist", file=sys.stderr)
        sys.exit(-1)

    files = [child for child in bin_dir.iterdir() if child.is_file()]
    if not files:
        print(f"[ERROR] App not found in {bin_dir}", file=sys.stderr)
        sys.exit(-1)

    if len(files) > 1:
        print(
            f"[ERROR] Multiple app candidates in binary location {bin_dir}. Specify app manually with --app.",
            file=sys.stderr,
        )
        sys.exit(-1)

    return files[0]


def find_dict(root: Path) -> Path:
    dict_dir = root / "dict"

    if not dict_dir.exists():
        print(f"[ERROR] dictionary location {dict_dir} does not exist", file=sys.stderr)
        sys.exit(-1)

    xml_dicts = [
        child
        for child in dict_dir.iterdir()
        if child.is_file() and child.name.endswith("Dictionary.xml")
    ]
    json_dicts = [
        child
        for child in dict_dir.iterdir()
        if child.is_file() and child.name.endswith("Dictionary.json")
    ]
    # Select json dictionary if available, otherwise use xml dictionary
    dicts = json_dicts if json_dicts else xml_dicts

    if not dicts:
        print(
            f"[ERROR] No dictionary found in dictionary location {dict_dir}",
            file=sys.stderr,
        )
        sys.exit(-1)

    if len(dicts) > 1:
        print(
            f"[ERROR] Multiple dictionaries of same type found in dictionary location {dict_dir}. Specify dictionary manually with --dictionary.",
            file=sys.stderr,
        )
        sys.exit(-1)

    return dicts[0]
