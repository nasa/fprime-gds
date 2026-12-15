####
# run_deployment.py:
#
# Runs a deployment. Starts a GUI, a TCPServer, and the deployment application.
####
import os
import signal
import sys
import copy
import functools
import webbrowser

from fprime_gds.executables.cli import (
    BinaryDeployment,
    ConfigDrivenParser,
    CompositeParser,
    CommParser,
    GdsParser,
    ParserBase,
    StandardPipelineParser,
    PluginArgumentParser,
)
from fprime_gds.common.communication.adapters.ip import IpAdapter
from fprime_gds.common.communication.adapters.tcp_fast import TcpFastServerAdapter
from fprime_gds.executables.utils import AppWrapperException, run_wrapped_application
from fprime_gds.plugin.system import Plugins

BASE_MODULE_ARGUMENTS = [sys.executable, "-u", "-m"]


def app_connection(parsed_args):
    """Address and port the auto-launched app should connect to, or None when the selected adapter does not host it"""
    if parsed_args.communication_selection == IpAdapter.get_name():
        return parsed_args.address, parsed_args.port
    if parsed_args.communication_selection == TcpFastServerAdapter.get_name():
        # A wildcard bind address cannot be connected to, so the app uses loopback
        address = parsed_args.tcp_fast_address
        if address in (None, "", TcpFastServerAdapter.DEFAULT_ADDRESS):
            address = TcpFastServerAdapter.LOOPBACK_ADDRESS
        return address, parsed_args.tcp_fast_port
    return None


def parse_args():
    """Parse command line arguments
    Gets an argument parsers to read the command line and process the arguments. Return
    the arguments in their namespace.

    :return: parsed argument namespace
    """
    # Get custom handlers for all executables we are running
    arg_handlers = [
        StandardPipelineParser,
        GdsParser,
        BinaryDeployment,
        CommParser,
        PluginArgumentParser,
    ]
    args, parser = ConfigDrivenParser.parse_args(
        arg_handlers, "Run F prime deployment and GDS"
    )
    return args


def launch_process(cmd, logfile=None, name=None, env=None, launch_time=5, cwd=None):
    """
    Launch a child subprocess. This subprocess will allow the child to run outside of the memory context of Python.

    :param cmd: list of command arguments to run by handing to subprocess.
    :param logfile: (optional) place to redirect output to for purposes of logging. Default: None, screen.
    :param name: (optional) short name for printing messages.
    :param env: (optional) environment to run in. Allows for special environment contexts.
    :param launch_time: (optional) time to launch the process, before rendering an error.
    :param cwd: (optional) working directory to run the process from.
    :return: running process
    """
    if name is None:
        name = str(cmd)
    print(f"[INFO] Ensuring {name} is stable for at least {launch_time} seconds")
    try:
        return run_wrapped_application(cmd, logfile, env, launch_time, cwd=cwd)
    except AppWrapperException as awe:
        print(f"[ERROR] {str(awe)}.", file=sys.stderr)
        try:
            if logfile is not None:
                with open(logfile) as file_handle:
                    for line in file_handle:
                        print(f"    [LOG] {line.strip()}", file=sys.stderr)
        except Exception:
            pass
        msg = f"Failed to run {name}"
        raise AppWrapperException(msg)


def launch_tts(parsed_args):
    """Launch the ThreadedTcpServer middleware application


    Args:
        parsed_args: parsed argument namespace
    Return:
        launched process
    """
    # Open log, and prepare to close it cleanly on exit
    tts_log = os.path.join(parsed_args.logs, "ThreadedTCP.log")
    # Launch the tcp server
    tts_cmd = BASE_MODULE_ARGUMENTS + [
        "fprime_gds.executables.tcpserver",
        "--port",
        str(parsed_args.tts_port),
        "--host",
        str(parsed_args.tts_addr),
    ]
    return launch_process(tts_cmd, logfile=tts_log, name="TCP Server")


def launch_html(parsed_args):
    """Launch the Flask application

    Args:
        parsed_args: parsed argument namespace
    Return:
        launched process
    """
    composite_parser = CompositeParser([StandardPipelineParser, ConfigDrivenParser])
    reproduced_arguments = StandardPipelineParser().reproduce_cli_args(parsed_args)
    if "--log-directly" not in reproduced_arguments:
        reproduced_arguments += ["--log-directly"]
    flask_env = os.environ.copy()
    flask_env.update(
        {
            "FLASK_APP": "fprime_gds.flask.app",
            "STANDARD_PIPELINE_ARGUMENTS": "|".join(reproduced_arguments),
            "SERVE_LOGS": "YES",
        }
    )
    if parsed_args.hash_file:
        flask_env.update({"FPRIME_HASHES_TXT_FILE": parsed_args.hash_file})
    gse_args = BASE_MODULE_ARGUMENTS + [
        "flask",
        "run",
        "--host",
        str(parsed_args.gui_addr),
        "--port",
        str(parsed_args.gui_port),
    ]
    ret = launch_process(gse_args, name="HTML GUI", env=flask_env, launch_time=2)
    ui_url = f"http://{str(parsed_args.gui_addr)}:{str(parsed_args.gui_port)}/"
    print(f"[INFO] Launched UI at: {ui_url}")

    if parsed_args.browser_auto_open:
        webbrowser.open(
            ui_url,
            new=0,
            autoraise=True,
        )

    return ret


def launch_app(parsed_args, connection=None):
    """Launch the raw application

    Args:
        parsed_args: parsed argument namespace
        connection: (address, port) the app connects to; defaults to the ip adapter's --ip-address/--ip-port
    Return:
        launched process
    """
    app_path = parsed_args.app
    logfile = os.path.join(parsed_args.logs, f"{app_path.name}.log")
    if parsed_args.application_arguments is not None:
        app_cmd = [app_path.absolute()] + parsed_args.application_arguments
    else:
        address, port = (
            connection
            if connection is not None
            else (parsed_args.address, parsed_args.port)
        )
        app_cmd = [app_path.absolute(), "-p", str(port), "-a", address]
    return launch_process(
        app_cmd,
        name=f"{app_path.name} Application",
        logfile=logfile,
        launch_time=1,
        cwd=app_path.parent,
    )


def launch_comm(parsed_args):
    """Launch the communication adapter process

    Args:
        parsed_args: parsed argument namespace
    Return:
        launched process
    """
    arguments = CommParser().reproduce_cli_args(parsed_args)
    arguments = (
        arguments + ["--log-directly"]
        if "--log-directly" not in arguments
        else arguments
    )
    app_cmd = BASE_MODULE_ARGUMENTS + ["fprime_gds.executables.comm"] + arguments
    return launch_process(
        app_cmd,
        name=f"comm[{parsed_args.communication_selection}] Application",
        launch_time=1,
    )


def launch_plugin(parsed_args, plugin_class_instance):
    """Launch a plugin instance"""
    plugin_name = getattr(
        plugin_class_instance,
        "get_name",
        lambda: plugin_class_instance.__class__.__name__,
    )()
    plugin_args = copy.deepcopy(parsed_args)
    # Set logging to use a subdirectory within the root logs directory
    plugin_logs = os.path.join(plugin_args.logs, plugin_name)
    os.mkdir(plugin_logs)
    plugin_args.logs = plugin_logs
    plugin_args.log_directly = True
    return launch_process(
        plugin_class_instance.get_process_invocation(plugin_args),
        name=f"{ plugin_name } Plugin App",
        launch_time=1,
    )


BRIDGED_TRANSPORTS = ("zmq", "threaded-tcp-server")


def exit_on_termination_signals():
    """Exit through the interpreter on SIGTERM and SIGHUP

    The launched processes are killed atexit, and atexit does not run when a signal's default action ends the
    interpreter. Exiting from the handler runs it, so a terminated launcher leaves no process behind.
    """

    def handler(signum, _frame):
        sys.exit(128 + signum)

    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), handler)


def main():
    """
    Main function used to launch processes.
    """
    parsed_args = parse_args()
    exit_on_termination_signals()
    launchers = []

    # Launch the middleware layer when the GDS owns it (ThreadedTcpServer); ZeroMQ and external transports need none
    if parsed_args.data_transport_selection == "threaded-tcp-server":
        launchers.append(launch_tts)

    # Check if we are running with communications: the comm bridge only serves the transports fprime-gds owns
    bridged = parsed_args.data_transport_selection in BRIDGED_TRANSPORTS
    if parsed_args.communication_selection != "none":
        if bridged:
            launchers.append(launch_comm)
        else:
            print(
                f"[WARNING] Not launching the comm bridge: the '{parsed_args.data_transport_selection}' data transport "
                "is not bridged by fprime-gds (the ground system owns the link to the deployment)",
                file=sys.stderr,
            )

    # Add app, if possible: without the comm bridge the app is only launched with explicit arguments
    if parsed_args.app:
        connection = app_connection(parsed_args) if bridged else None
        if connection is not None or parsed_args.application_arguments is not None:
            launchers.append(functools.partial(launch_app, connection=connection))
        else:
            print(
                f"[WARNING] App cannot be auto-launched without the {IpAdapter.get_name()} or "
                f"{TcpFastServerAdapter.get_name()} adapter",
                file=sys.stderr,
            )

    # Launch the desired GUI package
    if parsed_args.gui == "html":
        launchers.append(launch_html)

    # Launch launchers and wait for the last app to finish
    try:
        procs = [launcher(parsed_args) for launcher in launchers]
        _ = [
            launch_plugin(parsed_args, cls(namespace=parsed_args))
            for cls in Plugins.system().get_feature_classes("gds_app")
        ]
        _ = [
            instance().run(parsed_args)
            for instance in Plugins.system().get_feature_classes("gds_function")
        ]

        if not procs:
            print(
                "[ERROR] Nothing to run: no GUI, comm bridge, middleware, app or gds_app plugin selected",
                file=sys.stderr,
            )
            return 1
        print("[INFO] F prime is now running. CTRL-C to shutdown all components.")
        procs[-1].wait()
    except KeyboardInterrupt:
        print("[INFO] CTRL-C received. Exiting.")
    except Exception as exc:
        print(f"[INFO] Shutting down F prime due to error. {str(exc)}", file=sys.stderr)
        return 1
    # Processes are killed atexit
    return 0


if __name__ == "__main__":
    sys.exit(main())
