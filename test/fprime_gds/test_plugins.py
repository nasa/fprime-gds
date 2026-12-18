"""fprime_gds.test_plugins:

A set of pytest-enabled tests that are used to test the plugin architecture of the fprime_gds. This file defines a
number of plugins, instantiates a non-singleton plugin instance, and registers the plugins to it. These steps are
provided via the `plugins` fixture to tests.

@author lestarch
"""

import os
import signal
import subprocess
import sys
import time
from typing import Dict, Tuple
from unittest.mock import MagicMock

import pytest

from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from fprime_gds.common.communication.adapters.ip import IpAdapter
from fprime_gds.common.communication.adapters.base import NoneAdapter
from fprime_gds.common.communication.adapters.uart import SerialAdapter
from fprime_gds.common.communication.framing import FramerDeframer, FpFramerDeframer
from fprime_gds.common.communication.bridge.framing import NoOpFramerDeframer
from fprime_gds.common.decoders.file_decoder import FileDecoder
from fprime_gds.common.encoders.file_encoder import FileEncoder
from fprime_gds.common.pipeline.files import Filing
from fprime_gds.common.pipeline.standard import StandardPipeline
from fprime_gds.common.data_types.file_data import DataPacketData, StartPacketData
from fprime_gds.executables.cli import (
    FileTransferPluginParser,
    ParserBase,
    PluginArgumentParser,
    StandardPipelineParser,
)
from fprime_gds.executables.apps import GdsFunction, GdsApp, GdsStandardApp
from fprime_gds.plugin.definitions import gds_plugin_implementation, gds_plugin
from fprime_gds.plugin.system import Plugins


class BadSuperClass(object):
    """A bad framing plugin (inappropriate parent)

    This plugin implementation will fail to register as a "framing" plugin because it does not inherit from
    FramerDeframer.
    """

    @classmethod
    @gds_plugin_implementation
    def register_framing_plugin(cls):
        """Register a bad plugin"""
        return cls


class BadImplementation(FramerDeframer):
    """A bad framing plugin (inappropriate implementation)

    This plugin implementation will fail to register as a "framing" plugin because it does not implement all abstract
    methods required by the `FramerDeframer` class.
    """

    @classmethod
    @gds_plugin_implementation
    def register_framing_plugin(cls):
        """Register a bad plugin"""
        return cls


class Good(FramerDeframer):
    """A good framing plugin

    This plugin implementation inherits from the correct class and implements abstract functions. Thus, this plugin will
    register correctly as a "framing" plugin.
    """

    def frame(self, data):
        """Required function: frame data"""
        pass

    def deframe(self, data, no_copy=False):
        """Required function: deframe data"""
        pass

    @classmethod
    @gds_plugin_implementation
    def register_framing_plugin(cls):
        """Register a good plugin"""
        return cls


class GoodWithArgs(Good):
    """A good framing plugin including arguments

    This plugin implementation is the same "good" implementation with the addition of arguments requested from the
    plugin system. This implementation will take and store these arguments to prove the system.

    Additionally, this plugin implementation defines the `get_name` class method to provide a name for the plugin.
    """

    NAMED_PLUGIN_NAME = "good-with-args"

    def __init__(self, my_fancy_arg, fancy_2):
        """Fancy argument input processing"""
        self.my_fancy_arg = my_fancy_arg
        self.fancy_2 = fancy_2

    @classmethod
    def get_name(cls):
        """Return the name of this function"""
        return cls.NAMED_PLUGIN_NAME

    @classmethod
    def get_arguments(cls):
        """Return some argument specifications"""
        return {
            ("--my-fancy-arg",): {"type": str, "help": "Some help string"},
            ("--my-fancy-arg-with-dest",): {
                "dest": "fancy_2",
                "type": int,
                "help": "Some help string",
            },
        }

    @classmethod
    def check_arguments(cls, my_fancy_arg, fancy_2):
        """Check arguments to raise ValueError"""
        if fancy_2 < 0:
            raise ValueError("Must be positive")


class StartFunction(GdsFunction):
    """A plugin implementation that starts a function

    This plugin implementation creates a start-up function that will run on the invocation of the GDS.
    """

    def __init__(self, start_up_file):
        """Start-Up function file annotation"""
        self.start_up_function_file = start_up_file

    def run(self, parsed_args):
        """Run function"""
        with open(self.start_up_function_file, "a+") as file_handle:
            file_handle.write("ACK\n")

    @classmethod
    def get_name(cls):
        """Get name"""
        return "test-start-function"

    @classmethod
    def get_arguments(cls):
        """Get arguments"""
        return {
            ("--start-up-file",): {
                "type": str,
                "help": "File to run start-up function on",
                "required": True,
            }
        }

    @classmethod
    @gds_plugin_implementation
    def register_gds_function_plugin(cls):
        """Register a good plugin"""
        return cls


class StartApp(GdsApp):
    """A plugin implementation that starts a app in a separate process

    This plugin implementation creates a start-up application that will run in a separate process
    """

    def __init__(self, namespace, start_up_file):
        """Start-Up function file annotation"""
        super().__init__()
        self.start_up_app_file = start_up_file

    def get_process_invocation(self, parsed_args):
        """Process invocation"""
        return [sys.executable, __file__, self.start_up_app_file, "ACK-2"]

    @classmethod
    def get_name(cls):
        """Get name"""
        return "test-start-app"

    @classmethod
    def get_arguments(cls):
        """Get arguments"""
        return {
            ("--start-up-file",): {
                "type": str,
                "help": "File to run start-up function on",
                "required": True,
            }
        }

    @classmethod
    @gds_plugin_implementation
    def register_gds_app_plugin(cls):
        """Register a good plugin"""
        return cls


@gds_plugin(GdsStandardApp)
class StandardAppTester(GdsStandardApp):
    """A test plugin that uses the standard app functionality"""

    INIT_CALLED = False

    def __init__(
        self, test_arg, test_arg_with_default, start_up_file, **pipeline_arguments
    ):
        """Initialize the standard app tester"""
        super().__init__(**pipeline_arguments)
        self.test_arg = test_arg
        self.test_arg_with_default = test_arg_with_default
        self.start_up_file = start_up_file

    @classmethod
    def get_additional_arguments(cls) -> Dict[Tuple, Dict[str, str]]:
        """Function to provide additional command line arguments beyond the standard pipeline

        Override this function to provide additional arguments. The form of the arguments are the same as returned by
        standard plugins: a dictionary of tuple flags to argparse kwargs inputs.

        Return:
            dictionary of flag tuple to argparse kwargs
        """
        return {
            ("--test-arg",): {"type": str, "help": "Test argument", "required": True},
            ("--test-arg-with-default",): {
                "type": str,
                "help": "Test argument with default",
                "default": "test-default",
            },
            ("--start-up-file",): {
                "type": str,
                "help": "File to run start-up function on",
                "required": True,
            },
        }

    @classmethod
    def init(cls):
        """Allows standard application plugins to initialize before argument parsing is performed"""
        cls.INIT_CALLED = True

    def start(self, pipeline: StandardPipeline):
        """Start function to contain behavior based in standard pipeline"""
        with open(self.start_up_file, "a+") as file_handle:
            if self.INIT_CALLED:
                print("[TestStandardApp] init called", file=file_handle)
            print("[TestStandardApp] start called", file=file_handle)
            print("[TestStandardApp] test-arg", self.test_arg, file=file_handle)
            print(
                "[TestStandardApp] test-arg-with-default",
                self.test_arg_with_default,
                file=file_handle,
            )


@pytest.fixture()
def plugins():
    """Register test plugins as fixture for testing

    Create a `plugins` fixture that is a plugin system created to register specifically the test plugins on top of the
    installed and provided plugins.
    """
    system = Plugins(["communication", "framing"])
    system.register_plugin(BadSuperClass)
    system.register_plugin(BadImplementation)
    system.register_plugin(Good)
    system.register_plugin(GoodWithArgs)
    Plugins._singleton = system
    return system


@pytest.fixture()
def start_up(request):
    """Register test start up plugins as a fixture for testing"""
    parent_path = Path(__file__).parent
    extra_plugins, flags = request.param

    # Update the environment to side-load python
    environment = os.environ.copy()
    environment[Plugins.PLUGIN_ENVIRONMENT_VARIABLE] = extra_plugins
    environment["PYTHONPATH"] = f"{environment.get('PYTHONPATH', '')}:{parent_path}"
    # Prevent ConfigDrivenParser from picking up an ambient fprime-gds.yml (e.g. from a real
    # user's working directory or FPRIME_GDS_CONFIG_PATH), which would override the explicit
    # command-line arguments this test relies on.
    environment.pop("FPRIME_GDS_CONFIG_PATH", None)
    with TemporaryDirectory() as temp_dir:
        # Command line arguments including a temporary directory for the ZMQ transport
        # sockets used in this test.
        command_arguments = [
            "fprime-gds",
            "-n",
            "--dictionary",
            str(parent_path / "sample" / "dictionary.xml"),
            "--zmq-transport",
            f"ipc://{temp_dir}/fprime-test-in",
            f"ipc://{temp_dir}/fprime-test-out",
            "-g",
            "none",
            "--disable-custom-data-handlers",
        ] + flags
        with NamedTemporaryFile(mode="w+", dir=temp_dir) as temp_file:
            assert "" == temp_file.read(), "Failed to read empty file"
            command_arguments += ["--start-up-file", temp_file.name]
            # Run subprocess for 3 seconds then kill the GDS with 5 seconds to shut down
            process = subprocess.Popen(command_arguments, env=environment)
            time.sleep(3)
            process.send_signal(signal.SIGINT)
            _ = process.communicate(None, 5)
            yield temp_file


class ShadowingNoOp(FramerDeframer):
    """A framing plugin reusing the built-in "no-op" plugin name, as an outdated fprime-yamcs entry point does"""

    def frame(self, data):
        return data

    def deframe(self, data, no_copy=False):
        return data, b"", b""

    @classmethod
    def get_name(cls):
        return "no-op"

    @classmethod
    @gds_plugin_implementation
    def register_framing_plugin(cls):
        return cls


def test_duplicate_plugin_name_first_registered_wins(plugins, caplog):
    """A plugin registered later under an existing name must be dropped with a warning, keeping the first"""
    plugins.register_plugin(ShadowingNoOp)
    with caplog.at_level("WARNING", logger="fprime_gds.plugin.system"):
        no_ops = [plugin for plugin in plugins.get_plugins("framing") if plugin.get_name() == "no-op"]
    assert [plugin.plugin_class for plugin in no_ops] == [NoOpFramerDeframer]
    warnings = [record.getMessage() for record in caplog.records if "no-op" in record.getMessage()]
    assert len(warnings) == 1 and "Ignoring framing plugin 'no-op'" in warnings[0]


def test_duplicate_plugin_name_entry_point_order(monkeypatch, caplog):
    """A same-named plugin registered before the built-ins (env-module/entry-point order) wins; warned once per instance"""
    monkeypatch.setenv(Plugins.PLUGIN_ENVIRONMENT_VARIABLE, f"{ShadowingNoOp.__module__}:ShadowingNoOp")
    with caplog.at_level("WARNING", logger="fprime_gds.plugin.system"):
        system = Plugins(["framing"])
        framings = system.get_plugins("framing")
        system.get_plugins("framing")
    names = [plugin.get_name() for plugin in framings]
    assert len(names) == len(set(names))
    assert [plugin.plugin_class for plugin in framings if plugin.get_name() == "no-op"] == [ShadowingNoOp]
    warnings = [record.getMessage() for record in caplog.records if "no-op" in record.getMessage()]
    assert len(warnings) == 1 and NoOpFramerDeframer.__module__ in warnings[0]


def test_base_plugin(plugins):
    """Tests good framing plugins are returned"""
    plugin_options = plugins.get_plugins("framing")
    assert Good in [
        plugin.plugin_class for plugin in plugin_options
    ], "Good plugin not registered as expected"


def test_framing_builtin_plugins(plugins):
    """Tests good framing plugins are returned"""
    plugin_options = plugins.get_plugins("framing")
    assert FpFramerDeframer in [
        plugin.plugin_class for plugin in plugin_options
    ], "FpFramerDeframer plugin not registered as expected"


def test_communication_builtin_plugins(plugins):
    """Tests good framing plugins are returned"""
    plugin_options = plugins.get_plugins("communication")
    plugin_classes = [plugin.plugin_class for plugin in plugin_options]
    for expected in [IpAdapter, NoneAdapter, SerialAdapter]:
        assert (
            expected in plugin_classes
        ), f"{expected.__name__} plugin not registered as expected"


def test_plugin_categories(plugins):
    """Tests plugin categories"""
    plugin_categories = plugins.get_categories()
    assert sorted(plugin_categories) == sorted(
        ["communication", "framing"]
    ), "Detected plugin categories incorrect"


def test_plugin_validation(plugins):
    """Tests good framing plugins are returned"""
    plugin_options = plugins.get_plugins("framing")
    plugin_classes = [plugin.plugin_class for plugin in plugin_options]
    assert (
        BadSuperClass not in plugin_classes
    ), "Plugin with bad parent class not excluded as expected"
    assert (
        BadImplementation not in plugin_classes
    ), "Plugin with abstract implementation not excluded as expected"


def test_plugin_arguments(plugins):
    """Tests that arguments can be parsed and supplied to a plugin"""
    plugin_system = plugins
    a_string = "a_string"
    a_number = "201"
    to_parse = [
        "--framing",
        "good-with-args",
        "--my-fancy-arg",
        a_string,
        "--my-fancy-arg-with-dest",
        a_number,
    ]
    args, _ = ParserBase.parse_args(
        [
            PluginArgumentParser(plugin_system),
        ],
        arguments=to_parse,
    )
    assert (
        args.framing_selection == GoodWithArgs.NAMED_PLUGIN_NAME
    ), "Improper framing selection"
    instance = plugin_system.get_selected_class("framing")()
    assert isinstance(instance, GoodWithArgs), "Invalid instance created"
    assert instance.my_fancy_arg == a_string, "String argument did not bind"
    assert instance.fancy_2 == int(a_number), "Integer argument did not bind"


def test_plugin_check_arguments(plugins):
    """Tests that arguments are validated in plugins"""
    a_string = "a_string"
    a_number = "-20"
    to_parse = [
        "--framing",
        "good-with-args",
        "--my-fancy-arg",
        a_string,
        "--my-fancy-arg-with-dest",
        a_number,
    ]
    with pytest.raises(SystemExit):
        args, _ = ParserBase.parse_args(
            [
                PluginArgumentParser(plugins),
            ],
            arguments=to_parse,
        )


def test_plugin_decorator(plugins):
    """Test that the plugin decorator works with known good class"""

    @gds_plugin(FramerDeframer)
    class MyGood(FramerDeframer):
        def frame(self, data):
            pass

        def deframe(self, data, no_copy=False):
            pass

    plugins.register_plugin(MyGood)
    plugin_options = plugins.get_plugins("framing")
    assert MyGood in [
        plugin.plugin_class for plugin in plugin_options
    ], "MyGood plugin not registered as expected"


def test_plugin_decorator_without_class():
    """Test that the plugin decorator fails if a class is not provided"""
    with pytest.raises(Exception):

        @gds_plugin
        class MyGood(Good):
            pass


def test_plugin_decorator_class_mismatch():
    """Test that the plugin decorator fails if it is supplied the wrong plugin class"""
    with pytest.raises(Exception):

        @gds_plugin(StartApp)
        class MyGood(Good):  # Good is a FramerDeframer
            pass


def test_plugin_decorator_not_a_plugin():
    """Test that the plugin decorator fails if it is supplied a class which is not a plugin"""
    with pytest.raises(Exception):

        @gds_plugin(object)
        class MyGood(Good):  # Good is a FramerDeframer
            pass


@pytest.mark.parametrize("start_up", [(f"{__name__}:StartFunction", [])], indirect=True)
def test_start_function(start_up):
    """Test start-up functions"""
    assert "ACK\n" == start_up.read(), "Failed to read expected data"


@pytest.mark.parametrize(
    "start_up",
    [(f"{__name__}:StartFunction", ["--disable-test-start-function"])],
    indirect=True,
)
def test_disabled_start_function(start_up):
    """Test disabled start-up functions"""
    assert (
        "" == start_up.read()
    ), "Failed to read empty file: Function ran when disabled"


@pytest.mark.parametrize("start_up", [(f"{__name__}:StartApp", [])], indirect=True)
def test_start_app(start_up):
    """Test start-up functions"""
    assert "ACK-2\n" == start_up.read(), "Failed to read expected data"


@pytest.mark.parametrize(
    "start_up", [(f"{__name__}:StartApp", ["--disable-test-start-app"])], indirect=True
)
def test_disabled_start_app(start_up):
    """Test disabled start-up functions"""
    assert "" == start_up.read(), "Failed to read empty file"


@pytest.mark.parametrize(
    "start_up",
    [(f"{__name__}:StandardAppTester", ["--test-arg", "test"])],
    indirect=True,
)
def test_standard_app(start_up):
    """Test standard app functionality"""
    lines = [line.strip() for line in start_up.readlines()]
    expected_lines = [
        "[TestStandardApp] init called",
        "[TestStandardApp] start called",
        "[TestStandardApp] test-arg test",
        "[TestStandardApp] test-arg-with-default test-default",
    ]
    assert expected_lines[0] in lines, "Plugin not initialized"
    assert expected_lines[1] in lines, "Plugin not started"
    assert expected_lines[2] in lines, "Test argument not passed"
    assert expected_lines[3] in lines, "Test argument with default not passed"
    assert expected_lines == lines, "Ordering of lines not correct"


@pytest.mark.parametrize(
    "start_up",
    [
        (
            f"{__name__}:StandardAppTester",
            ["--test-arg", "test", "--test-arg-with-default", "test-non-default"],
        )
    ],
    indirect=True,
)
def test_standard_app_with_non_defaults(start_up):
    """Test standard app functionality"""
    lines = [line.strip() for line in start_up.readlines()]
    expected_lines = [
        "[TestStandardApp] init called",
        "[TestStandardApp] start called",
        "[TestStandardApp] test-arg test",
        "[TestStandardApp] test-arg-with-default test-non-default",
    ]
    assert expected_lines[0] in lines, "Plugin not initialized"
    assert expected_lines[1] in lines, "Plugin not started"
    assert expected_lines[2] in lines, "Test argument not passed"
    assert (
        expected_lines[3] in lines
    ), "Test argument with overridden default not passed"
    assert expected_lines == lines, "Ordering of lines not correct"


class OtherFiling(Filing):
    """A good filetransfer plugin, supplying another file uplinker and downlinker"""

    def setup_file_handling(self, *args, **kwargs):
        """Sets up nothing, but records the call"""
        self.setup_arguments = (args, kwargs)

    @classmethod
    def get_name(cls):
        """Name of this plugin"""
        return "other"

    @classmethod
    @gds_plugin_implementation
    def register_filetransfer_plugin(cls):
        """Register this plugin"""
        return cls


def test_filetransfer_plugin(tmp_path):
    """Tests the F Prime file protocol is the default filetransfer plugin, and the pipeline uses the selected one"""
    selected = {}
    for arguments in [(), ("--filetransfer-selection", "other")]:
        system = Plugins(["filetransfer"])
        system.register_plugin(OtherFiling)
        ParserBase.parse_args([PluginArgumentParser(system)], arguments=list(arguments))
        selected[arguments] = system.get_selected_class("filetransfer")()
    assert type(selected[()]) is Filing
    filing = selected[("--filetransfer-selection", "other")]
    assert type(filing) is OtherFiling
    pipeline = StandardPipeline()
    assert type(pipeline.files) is Filing
    pipeline.setup(None, MagicMock(), str(tmp_path), data_logging_enabled=False, cooldown=1, chunk=2, filing=filing)
    assert pipeline.files is filing
    args, kwargs = filing.setup_arguments
    coders = pipeline.coders
    assert args[1:4] == (coders.file_encoder, coders.file_decoder, pipeline.distributor)
    assert kwargs == {"cooldown": 1, "chunk": 2}


@pytest.mark.parametrize("arguments, expected", [([], Filing), (["--filetransfer-selection", "other"], OtherFiling)])
def test_filetransfer_selection_reaches_pipeline(monkeypatch, arguments, expected):
    """Tests the filetransfer plugin selected on the command line is the one the pipeline factory sets up"""
    system = Plugins(["filetransfer"])
    system.register_plugin(OtherFiling)
    monkeypatch.setattr("fprime_gds.executables.cli.Plugins", lambda categories: system)
    args_ns = MagicMock()
    assert FileTransferPluginParser in StandardPipelineParser.CONSTITUENTS
    parsed, _ = ParserBase.parse_args([FileTransferPluginParser], arguments=arguments)
    args_ns.filetransfer_class = parsed.filetransfer_class
    pipeline = MagicMock()
    StandardPipelineParser.pipeline_factory(args_ns, pipeline)
    assert type(pipeline.setup.call_args.kwargs["filing"]) is expected


def test_pipeline_factory_defaults_to_fprime_file_protocol():
    """Tests arguments that select no filetransfer plugin leave the pipeline with its F Prime file protocol"""
    args_ns, pipeline = MagicMock(), MagicMock()
    del args_ns.filetransfer_class
    StandardPipelineParser.pipeline_factory(args_ns, pipeline)
    assert pipeline.setup.call_args.kwargs["filing"] is None


def test_file_coders_carry_raw_bytes():
    """Tests the file encoder frames raw bytes and the file decoder forwards them, as other file protocols need"""
    decoder = FileDecoder()
    decoder.passthrough = True
    assert decoder.decode_api(b"\x01\x02\x03") == [b"\x01\x02\x03"]
    for raw in (b"\x01\x02\x03", bytearray(b"\x01\x02\x03"), memoryview(b"\x01\x02\x03")):
        assert FileEncoder().encode_api(raw).hex() == "5a5a5a5a000000050003010203"


def test_file_encoder_encodes_fprime_file_packets():
    """Tests the file encoder still serializes and frames the packets of the F Prime file protocol"""
    encoder = FileEncoder()
    start = encoder.encode_api(StartPacketData(1, 5, "a", "bc"))
    assert start.hex() == "5a5a5a5a000000100003" + "00" + "00000001" + "00000005" + "0161" + "026263"
    data = encoder.encode_api(DataPacketData(2, 3, b"\xaa\xbb"))
    assert data.hex() == "5a5a5a5a0000000f0003" + "01" + "00000002" + "00000003" + "0002" + "aabb"
    invalid = StartPacketData(1, 5, "a", "bc")
    invalid.packetType = MagicMock(value=9)
    with pytest.raises(Exception, match="Invalid packet type"):
        encoder.encode_api(invalid)


def main():
    """Run main entry point function for StartApp plugin

    The main function is run when the file is invoked not as a pytest set of test, but rather when it is run as part of
    the StartApp plugin. This main program writes the second argument to the file represented as the first.
    """
    with open(sys.argv[1], "a+") as file_handle:
        file_handle.write(f"{sys.argv[2]}\n")


if __name__ == "__main__":
    main()
