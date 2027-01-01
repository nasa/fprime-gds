"""
cli.py:

This file sets up the command line interface and argument parsing that is done to support the F prime executable tools
layer. It is designed to allow users to import standard sets of arguments that applied to the various aspects of the
code that they are importing.

@author mstarch
"""

import argparse
import datetime
import errno
import functools
import getpass
import itertools
import os
import platform
import re
import sys
from importlib.metadata import version

import yaml

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Required to set the checksum as a module variable
import fprime_gds.common.logger
from fprime_gds.common.communication.adapters.ip import check_port
from fprime_gds.common.models.dictionaries import Dictionaries
from fprime_gds.common.pipeline.standard import StandardPipeline
from fprime_gds.common.utils.config_manager import ConfigManager
from fprime_gds.executables.utils import find_app, find_dict, get_artifacts_root, get_deployment_names
from fprime_gds.plugin.definitions import PluginType
from fprime_gds.plugin.system import Plugins, PluginsNotLoadedException

GUIS = ["none", "html"]


class ParserBase(ABC):
    """Base parser for handling fprime command lines

    Parsers must define several functions. They must define "get_parser", which will produce a parser to parse the
    arguments, and an optional "handle_arguments" function to do any necessary processing of the arguments. Note: when
    handling arguments.
    """

    DESCRIPTION: Optional[str] = None
    # Parsers that create their own argument groups receive the parser, not a group, from CompositeParser
    FILLS_OWN_GROUPS = False

    @property
    def description(self) -> str:
        """Return parser description"""
        return (
            self.DESCRIPTION
            if self.DESCRIPTION is not None
            else "Unknown command line parser"
        )

    @abstractmethod
    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return argument list handled by this parser

        Produce the arguments that can be processed by multiple parsers. i.e. argparse, and pytest parsers are the
        intended consumers. Returns a tuple of dictionary of flag tuples (--flag, -f) to keyword arguments to pass to
        argparse and list of arguments calculated by the parser (generated).

        Returns:
            tuple of dictionary of flag tuple to keyword arguments, list of generated fields
        """

    def get_parser(self) -> argparse.ArgumentParser:
        """Return an argument parser to parse arguments here-in

        Produce a parser that will handle the given arguments. These parsers can be combined for a CLI for a tool by
        assembling them as parent processors to a parser for the given tool.

        Return:
            argparse parser for supplied arguments
        """
        parser = argparse.ArgumentParser(
            description=self.description,
            add_help=True,
            formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        )
        self.fill_parser(parser)
        return parser

    @staticmethod
    def safe_add_argument(parser, *flags, **keywords):
        """Add an argument allowing duplicates

        Add arguments to the parser (passes through *flags and **keywords) to the supplied parser. This method traps
        errors to prevent duplicates from crashing the system when two plugins use the same flags.

        Args:
            parser: parser or argument group to add arguments to
            *flags: positional arguments passed to `add_argument`
            **keywords: key word arguments passed to `add_argument`
        """
        try:
            parser.add_argument(*flags, **keywords)
        except argparse.ArgumentError:
            # flag has already been added, pass
            pass

    @classmethod
    def add_arguments_from_specification(cls, parser, arguments):
        """Safely add arguments to parser

        In parsers and plugins, arguments are represented as a map of flag tuples to argparse keyword arguments. This
        function will add arguments of that representation supplied as `arguments` to the supplied parser in a safe
        collision-avoidant manner.

        Args:
            parser: argparse Parser or ArgumentGroup, or anything with an `add_argument` function
            arguments: arguments specification

        """
        for flags, keywords in arguments.items():
            cls.safe_add_argument(parser, *flags, **keywords)

    def fill_parser(self, parser):
        """Fill supplied parser with arguments

        Fills the supplied parser with the arguments returned via the `get_arguments` method invocation. This
        implementation adds the arguments directly to the parser.

        Args:
            parser: parser to fill with arguments

        """
        self.add_arguments_from_specification(parser, self.get_arguments())

    def reproduce_cli_args(self, args_ns):
        """Reproduce the list of arguments needed on the command line"""

        def flag_member(flags, argparse_inputs) -> Tuple[str, str]:
            """Get the best CLI flag and namespace member"""
            best_flag = (
                [flag for flag in flags if flag.startswith("--")] + list(flags)
            )[0]
            member = argparse_inputs.get(
                "dest", re.sub(r"^-+", "", best_flag).replace("-", "_")
            )
            return best_flag, member

        def cli_arguments(flags, argparse_inputs) -> List[str]:
            """Get CLI argument list fro argument entry"""
            best_flag, member = flag_member(flags, argparse_inputs)
            value = getattr(args_ns, member, None)

            action = argparse_inputs.get("action", "store")
            assert action in [
                "store",
                "store_true",
                "store_false",
            ], f"{action} not supported by reproduce_cli_args"

            # Handle arguments
            if (action == "store_true" and value) or (
                action == "store_false" and not value
            ):
                return [best_flag]
            elif action != "store" or value is None:
                return []
            return [best_flag] + (
                [str(item) for item in value]
                if isinstance(value, list)
                else [str(value)]
            )

        cli_pairs = [
            cli_arguments(flags, argparse_ins)
            for flags, argparse_ins in self.get_arguments().items()
        ]
        return list(itertools.chain.from_iterable(cli_pairs))

    def handle_values(self, values: Dict[str, Any]):
        """Post-process the parser's arguments in dictionary form

        Handle arguments from the given parser in dictionary form. This will convert to/from the namespace and then
        delegate to handle_arguments.

        Args:
            args: arguments namespace of processed arguments
        Returns: dictionary with processed results of arguments.
        """
        return vars(self.handle_arguments(args=argparse.Namespace(**values), kwargs={}))

    @abstractmethod
    def handle_arguments(self, args, **kwargs):
        """Post-process the parser's arguments

        Handle arguments from the given parser. The expectation is that the "args" namespace is taken in, processed, and
        a new namespace object is returned with the processed variants of the arguments.

        Args:
            args: arguments namespace of processed arguments
        Returns: namespace with processed results of arguments.
        """

    @classmethod
    def parse_known_args(
        cls,
        parser_classes,
        description="No tool description provided",
        arguments=None,
        **kwargs,
    ):
        """Parse and post-process arguments

        Create a parser for the given application using the description provided. This will then add all specified
        ParserBase subclasses' get_parser output as parent parses for the created parser. Then all of the handle
        arguments methods will be called, and the final namespace will be returned. This will allow unknown arguments
        which are returned as the last tuple result.

        Args:
            parser_classes: a list of ParserBase subclasses that will be used to
            description: description passed ot the argument parser
            arguments: arguments to process, None to use command line input
        Returns: namespace with all parsed arguments from all provided ParserBase subclasses
        """
        return cls._parse_args(
            parser_classes, description, arguments, use_parse_known=True, **kwargs
        )

    @classmethod
    def parse_args(
        cls,
        parser_classes,
        description="No tool description provided",
        arguments=None,
        **kwargs,
    ):
        """Parse and post-process arguments

        Create a parser for the given application using the description provided. This will then add all specified
        ParserBase subclasses' get_parser output as parent parses for the created parser. Then all of the handle
        arguments methods will be called, and the final namespace will be returned. This does not allow unknown
        arguments.

        Args:
            parser_classes: a list of ParserBase subclasses that will be used to
            description: description passed ot the argument parser
            arguments: arguments to process, None to use command line input
        Returns: namespace with all parsed arguments from all provided ParserBase subclasses
        """
        return cls._parse_args(parser_classes, description, arguments, **kwargs)

    @staticmethod
    def _parse_args(
        parser_classes,
        description="No tool description provided",
        arguments=None,
        use_parse_known=False,
        **kwargs,
    ):
        """Parse and post-process arguments helper

        Create a parser for the given application using the description provided. This will then add all specified
        ParserBase subclasses' get_parser output as parent parses for the created parser. Then all of the handle
        arguments methods will be called, and the final namespace will be returned.

        This takes a function that will take in a parser and return the parsing function to call on arguments.

        Args:
            parse_function_processor: takes a parser, returns the parse function to call
            parser_classes: a list of ParserBase subclasses that will be used to
            description: description passed ot the argument parser
            arguments: arguments to process, None to use command line input
            use_parse_known: use parse_known_arguments from argparse

        Returns: namespace with all parsed arguments from all provided ParserBase subclasses
        """
        composition = CompositeParser(parser_classes, description)
        parser = composition.get_parser()
        effective_arguments = sys.argv[1:] if arguments is None else arguments
        try:
            if use_parse_known:
                args_ns, *unknowns = parser.parse_known_args(arguments)
            else:
                args_ns = parser.parse_args(arguments)
                unknowns = []
            args_ns = composition.handle_arguments(
                args_ns, arguments=effective_arguments, **kwargs
            )
        except ValueError as ver:
            print(f"[ERROR] Failed to parse arguments: {ver}", file=sys.stderr)
            parser.print_help()
            sys.exit(-1)
        except Exception as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            sys.exit(-1)
        return args_ns, parser, *unknowns

    @staticmethod
    def find_in(token, deploy, is_file=True):
        """
        Find token in deploy directory by walking the directory looking for reg-ex. This effectively finds a file in a
        subtree and provides the path to it. Returns None when not found

        :param token: token to search for in the directory structure
        :param deploy: directory to start with
        :param is_file: true if looking for file, otherwise false
        :return: full path to token in tree
        """
        for dirpath, dirs, files in os.walk(deploy):
            for check in files if is_file else dirs:
                if re.match(f"^{str(token)}$", check):
                    return os.path.join(dirpath, check)
        return None


class ConfigDrivenParser(ParserBase):
    """Parser that allows options from configuration and command line

    This parser reads a configuration file (if supplied) and uses the values to drive the inputs to arguments. Command
    line arguments will still take precedence over the configured values. The configuration file itself is resolved,
    in order of precedence: the -c/--config command-line flag, then the DEFAULT_CONFIGURATION_PATH_ENV environment
    variable, then the built-in 'fprime-gds.yml' default (DEFAULT_CONFIGURATION_PATH).
    """

    DEFAULT_CONFIGURATION_PATH = Path("fprime-gds.yml")

    # Takes precedence over DEFAULT_CONFIGURATION_PATH
    DEFAULT_CONFIGURATION_PATH_ENV = "FPRIME_GDS_CONFIG_PATH"

    # Set once set_default_configuration() is called, so the environment variable no longer
    # overrides DEFAULT_CONFIGURATION_PATH
    _DEFAULT_CONFIGURATION_EXPLICIT = False

    @classmethod
    def set_default_configuration(cls, path: Path):
        """Set path for (global) default configuration file

        Set the path for default configuration file. If unset, will use 'fprime-gds.yml'. Set to None to disable default
        configuration. Calling this function disables the environment variable override.
        """
        cls.DEFAULT_CONFIGURATION_PATH = path
        cls._DEFAULT_CONFIGURATION_EXPLICIT = True

    @classmethod
    def _env_configuration_path(cls):
        """Path from DEFAULT_CONFIGURATION_PATH_ENV, or None if unset/empty/overridden

        Shared by get_default_configuration() and handle_arguments() so both agree on whether
        set_default_configuration() has overridden the environment variable.
        """
        if cls._DEFAULT_CONFIGURATION_EXPLICIT:
            return None
        env_path = os.environ.get(cls.DEFAULT_CONFIGURATION_PATH_ENV)
        return Path(env_path) if env_path else None

    @classmethod
    def get_default_configuration(cls):
        """Get path for (global) default configuration file

        If set (and set_default_configuration() has not been called), the environment variable
        (DEFAULT_CONFIGURATION_PATH_ENV) overrides DEFAULT_CONFIGURATION_PATH. An empty value is treated the same as
        unset. If unset, will use 'fprime-gds.yml'.
        """
        return cls._env_configuration_path() or cls.DEFAULT_CONFIGURATION_PATH

    @classmethod
    def parse_args(
        cls,
        parser_classes,
        description="No tool description provided",
        arguments=None,
        **kwargs,
    ):
        """Parse and post-process arguments using inputs and config

        Parse the arguments in two stages: first parse the configuration data, ignoring unknown inputs, then parse the
        full argument set with the supplied configuration to fill in additional options.

        Args:
            parser_classes: a list of ParserBase subclasses that will be used to
            description: description passed ot the argument parser
            arguments: arguments to process, None to use command line input
        Returns: namespace with all parsed arguments from all provided ParserBase subclasses
        """
        ns, parser, _ = cls._parse_args(
            parser_classes, description, arguments, **kwargs
        )
        return ns, parser

    @classmethod
    def parse_known_args(
        cls,
        parser_classes,
        description="No tool description provided",
        arguments=None,
        **kwargs,
    ):
        """Parse and post-process known arguments using inputs and config

        Parse the arguments in two stages: first parse the configuration data, ignoring unknown inputs, then parse the
        full argument set with the supplied configuration to fill in additional options.

        Args:
            parser_classes: a list of ParserBase subclasses that will be used to
            description: description passed ot the argument parser
            arguments: arguments to process, None to use command line input
        Returns: namespace with all parsed arguments from all provided ParserBase subclasses
        """
        return cls._parse_args(
            parser_classes, description, arguments, use_parse_known=True, **kwargs
        )

    @staticmethod
    def _parse_args(
        parser_classes,
        description="No tool description provided",
        arguments=None,
        use_parse_known=False,
        **kwargs,
    ):
        arguments = sys.argv[1:] if arguments is None else arguments

        # Help should spill all the arguments, so delegate to the normal parsing flow including
        # this and supplied parsers
        if "-h" in arguments or "--help" in arguments:
            parsers = [ConfigDrivenParser] + parser_classes
            ParserBase.parse_args(parsers, description, arguments, **kwargs)
            sys.exit(0)

        # Custom flow involving parsing the arguments of this parser first, then passing the configured values
        # as part of the argument source
        ns_config, _, remaining = ParserBase.parse_known_args(
            [ConfigDrivenParser], description, arguments, **kwargs
        )
        config_options = ns_config.config_values.get("command-line-options", {})
        # Configuration files may be shared between tools; drop options unsupported by this tool
        argument_specs = CompositeParser(parser_classes, description).get_arguments()
        supported_flags = {flag for flags in argument_specs for flag in flags}
        extend_flags = {
            flag
            for flags, spec in argument_specs.items()
            if spec.get("action") in ("extend", "append")
            for flag in flags
        }
        unsupported = [
            option
            for option in (config_options or {})
            if f"--{option}" not in supported_flags
        ]
        for option in unsupported:
            print(
                f"[WARNING] Ignoring configured option '{option}' not supported by this tool",
                file=sys.stderr,
            )
            del config_options[option]
        config_args = ConfigDrivenParser.flatten_options(config_options, extend_flags)

        # Argparse allows repeated (overridden) arguments, thus the CLI override is accomplished by providing
        # remaining arguments after the configured ones
        if use_parse_known:
            ns_full, parser, remaining = ParserBase.parse_known_args(
                parser_classes, description, config_args + remaining, **kwargs
            )
        else:
            ns_full, parser = ParserBase.parse_args(
                parser_classes, description, config_args + remaining, **kwargs
            )
            remaining = []
        ns_final = argparse.Namespace(**vars(ns_config), **vars(ns_full))
        return ns_final, parser, remaining

    @staticmethod
    def flatten_options(configured_options, extend_flags=frozenset()):
        """Flatten options down to arguments

        Options whose flag is in extend_flags (extend/append actions) are emitted as one "--flag=value" per
        item so values beginning with "-" are not mistaken for flags by argparse.
        """
        flattened = []
        if configured_options is None:
            return flattened
        for option, value in configured_options.items():
            values = (
                []
                if value is None
                else (
                    [f"{item}" for item in value]
                    if isinstance(value, (list, tuple))
                    else [f"{value}"]
                )
            )
            if f"--{option}" in extend_flags:
                flattened.extend(f"--{option}={item}" for item in values)
            else:
                flattened.append(f"--{option}")
                flattened.extend(values)
        return flattened

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Arguments needed for config processing"""
        return {
            ("-c", "--config"): {
                "dest": "config",
                "required": False,
                "default": self.get_default_configuration(),
                "type": Path,
                "help": "Argument configuration file path. [default: %(default)s]",
            },
            ("-v", "--version"): {
                "action": "version",
                "version": version("fprime_gds"),
            },
        }

    def handle_arguments(self, args, **kwargs):
        """Handle the arguments

        Loads the configuration file specified and fills in the `config_values` attribute of the namespace with the
        loaded configuration dictionary. A file selected explicitly (via -c/--config or DEFAULT_CONFIGURATION_PATH_ENV)
        must exist, otherwise ValueError is raised; the implicit 'fprime-gds.yml' default is skipped when absent.
        """
        args.config_values = {}
        # Was a configuration file explicitly requested, vs. falling back to a default?
        # See _env_configuration_path() for why the env var is checked through that helper.
        arguments = kwargs.get("arguments", sys.argv[1:])
        explicitly_configured = (
            "-c" in arguments
            or "--config" in arguments
            or self._env_configuration_path() is not None
        )
        # Specified but non-existent config file is a hard error
        if explicitly_configured and not args.config.exists():
            raise ValueError(
                f"Specified configuration file '{args.config}' does not exist"
            )
        # Read configuration if the file was set and exists
        if args.config is not None and args.config.exists():
            print(f"[INFO] Reading command-line configuration from: {args.config}")
            with open(args.config, "r") as file_handle:
                try:
                    relative_base = args.config.parent.absolute()

                    def path_constructor(loader, node):
                        """Processes !PATH annotations as relative to current file"""
                        calculated_path = relative_base / loader.construct_scalar(node)
                        return calculated_path

                    yaml.SafeLoader.add_constructor("!PATH", path_constructor)
                    loaded = yaml.safe_load(file_handle)
                    args.config_values = loaded if loaded is not None else {}
                except Exception as exc:
                    raise ValueError(
                        f"Malformed configuration {args.config}: {exc}", exc
                    )
        return args


class DetectionParser(ParserBase):
    """Parser that detects items from a root/directory or deployment"""

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Arguments needed for root processing"""
        return {
            ("-d", "--deployment"): {
                "dest": "deployment",
                "action": "store",
                "required": False,
                "type": str,
                "help": "Deployment installation/build output directory. [default: install_dest field in settings.ini]",
            }
        }

    def handle_arguments(self, args, **kwargs):
        """Handle the root, detecting it if necessary"""
        if args.deployment:
            args.deployment = Path(args.deployment)
            return args
        args.deployment_detected = True
        artifacts_root = get_artifacts_root()
        detected_toolchain = artifacts_root / platform.system()
        # A deployment registered in a directory other than the project root must not fall back to another deployment
        registered = self.registers_deployment(Path.cwd())
        names = get_deployment_names(Path.cwd())
        # Deployments named for the current directory: host platform first, then the others by name
        platforms = [detected_toolchain]
        if artifacts_root.is_dir():
            platforms += sorted(
                child for child in artifacts_root.iterdir() if child.is_dir() and child != detected_toolchain
            )
        name, matches = Path.cwd().name, []
        for name in names:
            matches = [path / name for path in platforms if (path / name).is_dir()]
            if matches:
                break
        if matches and (len(matches) == 1 or matches[0].parent == detected_toolchain):
            args.deployment = matches[0]
            if len(matches) > 1:
                others = ", ".join(match.parent.name for match in matches[1:])
                print(
                    f"[INFO] Using {args.deployment} built for this host. '{name}' was also built for: {others}. "
                    "Choose another using: --deployment"
                )
            elif args.deployment.parent != detected_toolchain:
                print(f"[INFO] Using {args.deployment} built for platform '{args.deployment.parent.name}'")
            return args
        if matches:
            found = ", ".join(str(match) for match in matches)
            msg = f"Deployment '{name}' found for multiple platforms: {found}. Choose one using: --deployment <path>"
            raise Exception(msg)
        if not detected_toolchain.exists():
            msg = f"{detected_toolchain} does not exist. Make sure to build."
            raise Exception(msg)
        child_directories = [
            child for child in detected_toolchain.iterdir() if child.is_dir()
        ]
        if not child_directories:
            msg = f"No deployments found in {detected_toolchain}. Specify deployment with: --deployment"
            raise Exception(msg)
        # Works for the old structure where the bin, lib, and dict directories live immediately under the platform
        elif len(child_directories) == 3 and set(
            [path.name for path in child_directories]
        ) == {"bin", "lib", "dict"}:
            args.deployment = detected_toolchain
            return args
        elif len(child_directories) > 1:
            msg = f"Multiple deployments found in {detected_toolchain}. Choose using: --deployment"
            raise Exception(msg)
        if registered and names:
            looked_for = ", ".join(f"'{name}'" for name in names)
            msg = (
                f"No deployment named {looked_for} found in {artifacts_root}. Found: {child_directories[0]}. "
                "Build this deployment or choose a deployment using: --deployment <path>"
            )
            raise Exception(msg)
        args.deployment = child_directories[0]
        if registered:
            print(f"[INFO] Deployment name could not be determined from CMakeLists.txt. Using {args.deployment}")
        return args

    @staticmethod
    def registers_deployment(directory: Path) -> bool:
        """Check if directory, other than the project root, registers a deployment in its CMakeLists.txt"""
        cmake_file = directory / "CMakeLists.txt"
        if not cmake_file.is_file() or (directory / "settings.ini").is_file():
            return False
        return "register_fprime_deployment" in cmake_file.read_text(errors="ignore")


class BareArgumentParser(ParserBase):
    """Takes in the argument specification (used in plugins and get_arguments) to parse args

    This parser takes in and uses a raw specification of arguments as seen in plugins and arguments to perform argument
    parsing. The spec is a map of flag tuples to argparse kwargs.

    Argument handling only validates using the checking_function which is a function taking in keyword arguments for
    each cli argument specified. This function will be called as such: `checking_function(**args)`. Use None to skip
    argument checking.  checking_function should raise ValueError to indicate an error with an argument.
    """

    def __init__(self, specification, checking_function=None):
        """Initialize this parser with the provided specification"""
        self.specification = specification
        self.checking_function = checking_function

    def get_arguments(self):
        """Raw specification is returned immediately"""
        return self.specification

    def handle_arguments(self, args, **kwargs):
        """Handle argument calls checking function to validate"""
        if self.checking_function is not None:
            self.checking_function(**self.extract_arguments(args))
        return args

    def extract_arguments(self, args) -> Dict[str, Any]:
        """Extract argument values from the args namespace into a map matching the original specification

        This function extracts arguments matching the original specification and returns them as a dictionary of key-
        value pairs.

        Return:
            filled arguments dictionary
        """
        expected_args = self.specification
        argument_destinations = [
            (
                value["dest"]
                if "dest" in value
                else key[0].replace("--", "").replace("-", "_")
            )
            for key, value in expected_args.items()
        ]
        filled_arguments = {
            destination: getattr(args, destination)
            for destination in argument_destinations
        }
        return filled_arguments


class IndividualPluginParser(BareArgumentParser):
    """Parser for an individual plugin's command line

    A CLI parser for an individual plugin. This handles all the functions and arguments that apply to the parsing of a
    single plugin's arguments. It also handles FEATURE plugin disable flags.
    """

    def __init__(self, plugin_system: Plugins, plugin_class: type):
        """Initialize the plugin parser

        Args:
            plugin_system: Plugins object used to work with the plugin system
            plugin_class: plugin class used for this specific parser
        """
        # Add disable flags for feature type plugins
        super().__init__(plugin_class.get_arguments(), plugin_class.check_arguments)
        self.disable_flag_destination = (
            f"disable-{plugin_class.get_name()}".lower().replace("-", "_")
        )
        self.plugin_class = plugin_class
        self.plugin_system = plugin_system

    def get_arguments(self):
        """Get the arguments for this plugin

        The individual plugin parser will read the arguments from the supplied plugin class. Additionally, if the
        plugin_class's plugin_type is FEATURE then this parser will add an disable flag to allow users to turn disable
        the plugin feature.
        """
        arguments = {}
        if self.plugin_class.type == PluginType.FEATURE:
            arguments.update(
                {
                    (f"--disable-{self.plugin_class.get_name()}",): {
                        "action": "store_true",
                        "default": False,
                        "dest": self.disable_flag_destination,
                        "help": f"Disable the {self.plugin_class.category} plugin '{self.plugin_class.get_name()}'",
                    }
                }
            )
        arguments.update(super().get_arguments())
        return arguments

    def handle_arguments(self, args, **kwargs):
        """Handle the given arguments for a plugin

        This will process the arguments for a given plugin. Additionally, it will construct the plugin object and
        supply the constructed object to the plugin system if the plugin is a selection or is enabled.

        Args:
            args: argparse namespace
        """
        arguments = super().handle_arguments(
            args, **kwargs
        )  # Perform argument checking first
        if not getattr(args, self.disable_flag_destination, False):
            # Remove the disable flag from the arguments
            plugin_arguments = {
                key: value
                for key, value in self.extract_arguments(arguments).items()
                if key != self.disable_flag_destination
            }

            plugin_zero_argument_class = functools.partial(
                self.plugin_class.get_implementor(), **plugin_arguments
            )
            self.plugin_system.add_bound_class(
                self.plugin_class.category, plugin_zero_argument_class
            )
        return arguments

    def get_plugin_class(self):
        """Plugin class accessor"""
        return self.plugin_class


class PluginArgumentParser(ParserBase):
    """Parser for arguments coming from plugins"""

    FILLS_OWN_GROUPS = True

    DESCRIPTION = "Plugin options"
    # Defaults:
    FPRIME_CHOICES = {
        "framing": "space-packet-space-data-link",
        "communication": "ip",
        "data_transport": "zmq",
    }
    SINGLETON_EXCLUDED_CATEGORIES = ("data_transport",)

    def __init__(self, plugin_system: Plugins = None):
        """Initialize the plugin information for this parser

        This will initialize this plugin argument parser with the supplied plugin system. If not supplied this will use
        the system plugin singleton, which is configured elsewhere.
        """
        # Accept the supplied plugin system defaulting to the global singleton. Categories owned by a dedicated parser
        # (data_transport is owned by MiddleWareParser) are skipped on the singleton so they are bound exactly once.
        excluded = self.SINGLETON_EXCLUDED_CATEGORIES if plugin_system is None else ()
        self.plugin_system = plugin_system if plugin_system else Plugins.system()
        self._plugin_map = {
            category: [
                IndividualPluginParser(self.plugin_system, plugin)
                for plugin in self.plugin_system.get_plugins(category)
            ]
            for category in self.plugin_system.get_categories()
            if category not in excluded
        }

    def fill_parser(self, parser):
        """Fill supplied parser with grouped arguments

        Fill the supplied parser with arguments from the `get_arguments` method invocation. This implementation groups
        arguments based on the constituent parser that the argument comes from. Category specific arguments are also
        added (i.e. SELECTION type selection arguments).

        Args:
            parser: parser to fill
        """
        for category, plugin_parsers in self._plugin_map.items():
            # Add category specific flags (selection flags, etc)
            argument_group = parser.add_argument_group(
                title=f"{category.replace('_', ' ').title()} Plugin Options"
            )
            self.add_arguments_from_specification(
                argument_group, self.get_category_arguments(category)
            )

            # Handle the individual plugin parsers
            for plugin_parser in plugin_parsers:
                plugin = plugin_parser.get_plugin_class()
                argument_group = parser.add_argument_group(
                    title=f"{category.replace('_', ' ').title()} Plugin '{plugin.get_name()}' Options"
                )
                plugin_parser.fill_parser(argument_group)

    def get_category_arguments(self, category):
        """Get category arguments for a given plugin category

        This function will generate category arguments for the supplied category. These arguments will follow the
        standard argument specification of a dictionary of flag tuples to argparse keyword arguments.

        Currently category specific arguments are just selection flags for SELECTION type plugins.

        Args:
            category: category arguments
        """
        plugin_type = self.plugin_system.get_category_plugin_type(category)
        plugins = [
            plugin_parser.get_plugin_class()
            for plugin_parser in self._plugin_map[category]
        ]

        arguments: Dict[Tuple[str, ...], Dict[str, Any]] = {}

        # Add category options: SELECTION plugins add a selection flag
        if plugin_type == PluginType.SELECTION:
            arguments.update(
                {
                    (f"--{category.replace('_', '-')}-selection",): {
                        "dest": f"{category}_selection",
                        "choices": [choice.get_name() for choice in plugins],
                        "help": f"Select {category.replace('_', ' ')} implementer.",
                        "default": self.FPRIME_CHOICES.get(
                            category, list(plugins)[0].get_name()
                        ),
                    }
                }
            )
        return arguments

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments to used in plugin system

        This will return the command line arguments all the plugins contained within the supplied plugin system. This
        will recursively return plugins from all of the IndividualPluginParser objects composing this plugin argument
        parser. Arguments are returned in the standard specification form of tuple of flags mapped to a dictionary of
        argparse kwarg inputs.
        """
        arguments: Dict[Tuple[str, ...], Dict[str, Any]] = {}
        for category, plugin_parsers in self._plugin_map.items():
            arguments.update(self.get_category_arguments(category))
            [
                arguments.update(plugin_parser.get_arguments())
                for plugin_parser in plugin_parsers
            ]
        return arguments

    def handle_arguments(self, args, **kwargs):
        """Handle the plugin arguments

        This will handle the plugin arguments delegating each to the IndividualPluginParser. For SELECTION plugins this
        will bind a single instance of the selected plugin to its arguments. For FEATURE plugins it will bind arguments
        to every enabled plugin. Bound plugins are registered with the plugin system.
        """
        for category, plugin_parsers in self._plugin_map.items():
            plugin_type = self.plugin_system.get_category_plugin_type(category)
            self.plugin_system.start_loading(category)
            # Selection plugins choose one plugin and instantiate it
            if plugin_type == PluginType.SELECTION:
                try:
                    self.plugin_system.get_selected_class(category)
                except PluginsNotLoadedException:
                    selection_string = getattr(args, f"{category}_selection")
                    matching_plugin_parsers = [
                        plugin_parser
                        for plugin_parser in plugin_parsers
                        if plugin_parser.get_plugin_class().get_name()
                        == selection_string
                    ]
                    assert (
                        len(matching_plugin_parsers) == 1
                    ), "Plugin selection system failed"
                    args = matching_plugin_parsers[0].handle_arguments(args, **kwargs)
            # Feature plugins instantiate all enabled plugins
            elif plugin_type == PluginType.FEATURE:
                for plugin_parser in plugin_parsers:
                    args = plugin_parser.handle_arguments(args, **kwargs)
        return args


class CompositeParser(ParserBase):
    """Composite parser handles parsing as a composition of multiple other parsers"""

    FILLS_OWN_GROUPS = True

    def __init__(self, constituents, description=None):
        """Construct this parser by instantiating the sub-parsers"""
        self.given = description
        constructed = [
            constituent() if callable(constituent) else constituent
            for constituent in constituents
        ]
        # Check to ensure everything passed in became a ParserBase after construction
        for i, construct in enumerate(constructed):
            assert isinstance(
                construct, ParserBase
            ), f"{construct.__class__.__name__} ({i}) not a ParserBase child"
        flattened = [
            item.constituents if isinstance(item, CompositeParser) else [item]
            for item in constructed
        ]
        self.constituent_parsers = {*itertools.chain.from_iterable(flattened)}

    def fill_parser(self, parser):
        """File supplied parser with grouped arguments

        Fill the supplied parser with arguments from the `get_arguments` method invocation. This implementation groups
        arguments based on the constituent that sources the argument.

        Args:
            parser: parser to fill
        """
        for constituent in sorted(self.constituents, key=lambda x: x.description):
            if constituent.FILLS_OWN_GROUPS:
                constituent.fill_parser(parser)
            else:
                argument_group = parser.add_argument_group(
                    title=constituent.description
                )
                constituent.fill_parser(argument_group)

    @property
    def constituents(self):
        """Get constituent"""
        return self.constituent_parsers

    @property
    def description(self):
        """Return parser description"""
        return (
            self.given
            if self.given
            else ",".join(item.description for item in self.constituents)
        )

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Get the argument from all constituents"""
        arguments = {}
        for constituent in self.constituents:
            arguments.update(constituent.get_arguments())
        return arguments

    def reproduce_cli_args(self, args_ns):
        """Reproduce the CLI arguments of every constituent, letting each constituent apply its own rules"""
        reproduced = []
        for constituent in self.constituents:
            reproduced.extend(constituent.reproduce_cli_args(args_ns))
        return reproduced

    def handle_arguments(self, args, **kwargs):
        """Process all constituent arguments"""
        for constituent in self.constituents:
            args = constituent.handle_arguments(args, **kwargs)
        return args


class CommExtraParser(ParserBase):
    """Parses extra communication arguments"""

    DESCRIPTION = "Communications options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Get arguments for the comm-layer parser"""
        com_arguments = {
            ("--output-unframed-data",): {
                "dest": "output_unframed_data",
                "action": "store",
                "nargs": "?",
                "help": "Log unframed data to supplied file relative to log directory. Use '-' for standard out.",
                "default": None,
                "const": "unframed.log",
                "required": False,
            },
        }
        return com_arguments

    def handle_arguments(self, args, **kwargs):
        return args


class LogDeployParser(ParserBase):
    """
    A parser that handles log files by reading in a '--logs' directory or a '--deploy' directory to put the logs into
    as a default. This is useful as a parsing fragment for any application that produces log files and needs these logs
    to end up in the proper place.
    """

    DESCRIPTION = "Logging options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments to parse logging options"""
        return {
            ("-l", "--logs"): {
                "dest": "logs",
                "action": "store",
                "default": os.path.join(os.getcwd(), "logs"),
                "type": str,
                "help": "Logging directory. Created if non-existent. [default: %(default)s]",
            },
            ("--log-directly",): {
                "dest": "log_directly",
                "action": "store_true",
                "default": False,
                "help": "Logging directory is used directly, no extra dated directories created.",
            },
            ("--log-to-stdout",): {
                "action": "store_true",
                "default": False,
                "help": "Log to standard out along with log output files",
            },
            ("--log-level-gds",): {
                "action": "store",
                "dest": "log_level_gds",
                "choices": ["DEBUG", "INFO", "WARNING", "ERROR"],
                "default": "INFO",
                "help": "Set the logging level of GDS processes [default: %(default)s]",
            },
            ("--disable-data-logging",): {
                "action": "store_true",
                "default": False,
                "help": "Disable logging of each data item",
            },
            ("--log-prefix",): {
                "dest": "log_prefix",
                "action": "store",
                "default": None,
                "type": str,
                "help": "Prefix for log directory names (e.g. 'fprime-gds-<timestamp>'). "
                "Auto-detected from tool name when not specified. Use '' to disable. [default: auto-detect]",
            },
        }

    def handle_arguments(self, args, **kwargs):
        """
        Read the arguments specified in this parser and validate the expected inputs.

        :param args: parsed arguments as namespace
        :return: args namespace
        """
        # Get logging dir
        if not args.log_directly:
            # Auto-detect prefix from tool name if not explicitly provided
            if args.log_prefix is None:
                tool_name = os.path.basename(sys.argv[0])
                if tool_name.endswith(".py"):
                    tool_name = tool_name[:-3]
                args.log_prefix = tool_name

            timestamp = datetime.datetime.now().strftime("%Y_%m_%d-%H_%M_%S")
            dir_name = (
                f"{args.log_prefix}-{timestamp}" if args.log_prefix else timestamp
            )
            args.logs = os.path.abspath(os.path.join(args.logs, dir_name))
            # A dated directory has been set, all log handling must now be direct
            args.log_directly = True

        # Make sure directory exists
        try:
            os.makedirs(args.logs, exist_ok=True)
        except OSError as osexc:
            if osexc.errno != errno.EEXIST:
                raise
        # Setup the basic python logging
        fprime_gds.common.logger.configure_py_log(
            args.logs, mirror_to_stdout=args.log_to_stdout, log_level=args.log_level_gds
        )
        return args


class MiddleWareParser(ParserBase):
    """
    Middleware (data transport) parser. Selects the data transport plugin (`--data-transport-selection`, default
    `zmq`) and parses the arguments of the available transports. The selected plugin produces the connection URI
    (`args.connection_uri`) and the bound transport class (`args.connection_transport`) used by StandardPipeline.

    `--no-zmq` is kept as a deprecated alias of `--data-transport-selection threaded-tcp-server`.
    """

    DESCRIPTION = "Middleware options"
    FILLS_OWN_GROUPS = True
    CATEGORY = "data_transport"
    DEFAULT_TRANSPORT = "zmq"
    # The deprecation warning is printed once per process even though the arguments are parsed several times
    deprecation_warned = False
    NO_ZMQ_TRANSPORT = "threaded-tcp-server"

    def __init__(self):
        """Create the parser; the private plugin system is loaded lazily on first use"""
        self._plugin_parser = None

    @property
    def plugin_parser(self) -> "PluginArgumentParser":
        """Plugin argument parser over a private plugin system limited to the data transport category

        A private plugin system is used, as the GDS apps configure the singleton plugin system with other categories.
        It is created on first use so that constructing this parser at import time does not trigger plugin loading.
        """
        if self._plugin_parser is None:
            self._plugin_parser = PluginArgumentParser(Plugins([self.CATEGORY]))
        return self._plugin_parser

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments necessary to select and connect to the GDS data transport"""
        deprecated_arguments = {
            ("--no-zmq",): {
                "dest": "zmq",
                "action": "store_false",
                "help": "[DEPRECATED] Alias of '--data-transport-selection threaded-tcp-server'.",
                "default": True,
            },
        }
        arguments = {**deprecated_arguments, **self.plugin_parser.get_arguments()}
        # Parse the selection without a default so an explicit selection can be told apart from the default when the
        # deprecated alias is also given; the default is applied in handle_arguments
        selection_flag = (f"--{self.CATEGORY.replace('_', '-')}-selection",)
        arguments[selection_flag] = {
            **arguments[selection_flag],
            "default": None,
            "help": f"Select data transport implementer [default: {self.DEFAULT_TRANSPORT}]",
        }
        return arguments

    def fill_parser(self, parser):
        """Fill the parser with the deprecated aliases and the grouped transport plugin arguments"""
        argument_group = parser.add_argument_group(title=self.description)
        self.add_arguments_from_specification(
            argument_group,
            {flags: keywords for flags, keywords in self.get_arguments().items() if flags[0] == "--no-zmq"},
        )
        self.plugin_parser.fill_parser(parser)
        # The selection parses to None when not given (the default is applied in handle_arguments, so an explicit
        # selection can be told apart from it); the help shows the real default instead of None
        destination = f"{self.CATEGORY}_selection"
        parser.set_defaults(**{destination: None})
        for action in parser._actions:
            if action.dest == destination:
                action.default = argparse.SUPPRESS
                action.help = self.get_arguments()[(f"--{self.CATEGORY.replace('_', '-')}-selection",)]["help"]

    def handle_arguments(self, args, **kwargs):
        """
        Resolves the deprecated aliases, binds the selected transport plugin to its arguments and computes the
        connection URI for it. For the TCP transport owned by this process (not a client) the server port is checked
        to be available before use.

        :param args: parsed argument namespace
        :return: args namespace
        """
        is_client = kwargs.get("client", False)
        selection = getattr(args, f"{self.CATEGORY}_selection", None)
        selection = None if selection == argparse.SUPPRESS else selection
        if not getattr(args, "zmq", True):
            if selection not in (None, self.NO_ZMQ_TRANSPORT):
                raise ValueError(
                    f"--no-zmq (deprecated alias of --data-transport-selection {self.NO_ZMQ_TRANSPORT}) conflicts "
                    f"with --data-transport-selection {selection}"
                )
            if not MiddleWareParser.deprecation_warned:
                print(
                    f"[WARNING] --no-zmq is deprecated, use --data-transport-selection {self.NO_ZMQ_TRANSPORT}",
                    file=sys.stderr,
                )
                MiddleWareParser.deprecation_warned = True
            selection = self.NO_ZMQ_TRANSPORT
        args.data_transport_selection = self.DEFAULT_TRANSPORT if selection is None else selection
        # Bind afresh on every call: the plugin system would otherwise keep the first selection of a reused parser
        self.plugin_parser.plugin_system.clear_bound_classes(self.CATEGORY)
        args = self.plugin_parser.handle_arguments(args, **kwargs)
        bound_transport = self.plugin_parser.plugin_system.get_selected_class(self.CATEGORY)
        transport_class = getattr(bound_transport, "func", bound_transport)
        transport_arguments = getattr(bound_transport, "keywords", {})
        args.connection_transport = bound_transport
        args.connection_uri = transport_class.get_connection_uri(client=is_client, **transport_arguments)
        if args.data_transport_selection == self.NO_ZMQ_TRANSPORT and not is_client:
            check_port(args.tts_addr, args.tts_port)
        return args

    def reproduce_cli_args(self, args_ns):
        """Reproduce the transport arguments using the selection flag, never the deprecated alias

        Handled namespaces (child processes) already carry the selection; an unhandled namespace (the pytest plugin's)
        that was given `--no-zmq` gets the selection the alias stands for.
        """
        reproduced = [argument for argument in super().reproduce_cli_args(args_ns) if argument != "--no-zmq"]
        selection_flag = f"--{self.CATEGORY.replace('_', '-')}-selection"
        if not getattr(args_ns, "zmq", True) and selection_flag not in reproduced:
            reproduced += [selection_flag, self.NO_ZMQ_TRANSPORT]
        return reproduced


class DictionaryParser(DetectionParser):
    """Parser for locating and loading dictionary information

    IMPORTANT: Since this parser loads global configuration that other parsers may depend on
    (only framing plugin at this time), it is recommended to list it first in any CompositeParser
    Not doing so would mean other parsers don't have access to dictionary config at handle_arguments time.

    This parser loads all dictionary elements and make them available for later use.
    It also updates the global ConfigManager with all type and constant definitions found
    in the dictionary.
    """

    DESCRIPTION = "Dictionary options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Arguments to handle dictionary."""
        return {
            **super().get_arguments(),
            **{
                ("--dictionary",): {
                    "dest": "dictionary",
                    "action": "store",
                    "default": None,
                    "required": False,
                    "type": str,
                    "help": "Path to dictionary. Overrides automatic dictionary detection.",
                },
                ("--packet-spec",): {
                    "dest": "packet_spec",
                    "action": "store",
                    "default": None,
                    "required": False,
                    "type": str,
                    "help": "Path to packet XML specification (should not be used if JSON packet definitions are used).",
                },
                ("--packet-set-name",): {
                    "dest": "packet_set_name",
                    "action": "store",
                    "default": None,
                    "required": False,
                    "type": str,
                    "help": "Name of packet set defined in the JSON dictionary.",
                },
            },
        }

    def handle_arguments(self, args, **kwargs):
        """Handle arguments as parsed"""
        # Find dictionary setting via "dictionary" argument or the "deploy" argument
        if args.dictionary is not None and not os.path.exists(args.dictionary):
            msg = f"Dictionary file {args.dictionary} does not exist"
            raise ValueError(msg)
        elif args.dictionary is None:
            args = super().handle_arguments(args, **kwargs)
            args.dictionary = find_dict(args.deployment)

        # Load dictionaries into global config and add it to args namespace
        args.dictionaries = Dictionaries.load_dictionaries_into_config(
            args.dictionary, args.packet_spec, args.packet_set_name
        )
        return args


class HashFileParser(DictionaryParser):
    """Parser for detecting and loading the hashes.txt file for hash decoding"""

    DESCRIPTION = "Hash file options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        return {
            ("--hash-file",): {
                "dest": "hash_file",
                "action": "store",
                "required": False,
                "type": str,
                "help": "Path to hashes.txt file map (found under build-artifacts dir by default)",
            }
        }

    def handle_arguments(self, args, **kwargs):
        if args.hash_file:
            args.hash_file = Path(args.hash_file)
            if not args.hash_file.exists():
                msg = f"[ERROR] hash file location {args.hash_file} does not exist"
                print(msg, file=sys.stderr)
                sys.exit(-1)
            return args

        if args.deployment is None:
            super().handle_arguments(args, **kwargs)
        if args.deployment:
            hash_file = (Path(args.deployment) / ".." / ".." / "hashes.txt").resolve()
            args.hash_file = hash_file if hash_file.exists() else None
        return args


class FileHandlingParser(ParserBase):
    """Parser for deployments"""

    DESCRIPTION = "File handling options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Arguments to handle deployments"""

        username = getpass.getuser()

        return {
            ("--file-storage-directory",): {
                "dest": "files_storage_directory",
                "action": "store",
                "default": "/tmp/" + username,
                "required": False,
                "type": str,
                "help": "Directory to store uplink and downlink files. Default: %(default)s",
            },
            ("--file-uplink-cooldown",): {
                "dest": "file_uplink_cooldown",
                "action": "store",
                "default": 0,
                "required": False,
                "type": float,
                "help": "Cooldown period between file uplink packets. Default: %(default)s S",
            },
            ("--file-uplink-chunk-size",): {
                "dest": "file_uplink_chunk_size",
                "action": "store",
                "default": 256,
                "required": False,
                "type": int,
                "help": "Size of the data payload for a file uplink. Default: %(default)s",
            },
        }

    def handle_arguments(self, args, **kwargs):
        """Handle arguments as parsed"""
        try:
            Path(args.files_storage_directory).mkdir(parents=True, exist_ok=True)
        except PermissionError:
            raise PermissionError(
                f"{args.files_storage_directory} is not writable. Fix permissions or change storage directory with --file-storage-directory."
            )
        return args


class HistoryParser(ParserBase):
    """Parser for the pipeline's in-memory history behavior"""

    DESCRIPTION = "History options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Arguments controlling how the pipeline's history is retained"""
        return {
            ("--no-clear-history",): {
                "dest": "no_clear_history",
                "action": "store_true",
                "default": False,
                "help": "Do not clear history as it is retrieved by GDS clients (e.g. the web UI). By "
                "default, history is cleared once seen so a client connecting after data has "
                "already arrived (a race between the deployment starting and the UI loading) will "
                "miss it. Setting this retains all history for the lifetime of the process.",
            },
        }

    def handle_arguments(self, args, **kwargs):
        """Handle arguments as parsed"""
        return args


class StandardPipelineParser(CompositeParser):
    """Standard pipeline argument parser: combination of MiddleWare and"""

    CONSTITUENTS = [
        DictionaryParser,
        HashFileParser,
        FileHandlingParser,
        MiddleWareParser,
        LogDeployParser,
        HistoryParser,
    ]

    def __init__(self):
        """Initialization"""
        super().__init__(
            constituents=self.CONSTITUENTS, description="Standard pipeline setup"
        )

    @staticmethod
    def get_data_transport_plugins():
        """Available data transport plugins (built-in and installed), independent of the singleton plugin system"""
        return Plugins(["data_transport"]).get_plugins("data_transport")

    @staticmethod
    def pipeline_factory(args_ns, pipeline=None) -> StandardPipeline:
        """A factory of the standard pipeline given the handled arguments"""
        pipeline_arguments = {
            "config": ConfigManager.get_instance(),
            "dictionaries": args_ns.dictionaries,
            "file_store": args_ns.files_storage_directory,
            "logging_prefix": args_ns.logs,
            "data_logging_enabled": not args_ns.disable_data_logging,
            "cooldown": args_ns.file_uplink_cooldown,
            "chunk": args_ns.file_uplink_chunk_size,
        }
        pipeline = pipeline if pipeline else StandardPipeline()
        pipeline.transport_implementation = args_ns.connection_transport
        try:
            pipeline.setup(**pipeline_arguments)
            pipeline.connect(args_ns.connection_uri)
        except Exception:
            # In all error cases, pipeline should be shutdown before continuing with exception handling
            try:
                pipeline.disconnect()
            finally:
                raise
        return pipeline


class CommParser(CompositeParser):
    """Comm Executable Parser"""

    CONSTITUENTS = [
        DictionaryParser,  # needed to get types from dictionary for framing
        CommExtraParser,
        MiddleWareParser,
        LogDeployParser,
    ]

    def __init__(self):
        """Initialization"""
        # Added here to ensure the call to Plugins does not interfere with the full plugin system
        comm_plugin_parser_instance = PluginArgumentParser(
            Plugins(["communication", "framing"])
        )
        super().__init__(
            constituents=self.CONSTITUENTS + [comm_plugin_parser_instance],
            description="Communications bridge application",
        )


class GdsParser(ParserBase):
    """
    Provides a parser for the following arguments:

    - dictionary: path to dictionary, either a folder for py_dicts, or a file for XML dicts
    - logs: path to logging path
    - config: configuration for GDS.

    Note: deployment can help in setting both dictionary and logs, but isn't strictly required.
    """

    DESCRIPTION = "GUI options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments necessary to run a binary deployment via the GDS"""
        return {
            ("-g", "--gui"): {
                "choices": GUIS,
                "dest": "gui",
                "type": str,
                "help": "Set the desired GUI system for running the deployment. [default: %(default)s]",
                "default": "html",
            },
            ("--gui-addr",): {
                "dest": "gui_addr",
                "action": "store",
                "default": "127.0.0.1",
                "required": False,
                "type": str,
                "help": "Set the GUI server address [default: %(default)s]",
            },
            ("--gui-port",): {
                "dest": "gui_port",
                "action": "store",
                "default": "5000",
                "required": False,
                "type": str,
                "help": "Set the GUI server address [default: %(default)s]",
            },
            ("--skip-browser-open",): {
                "dest": "browser_auto_open",
                "action": "store_false",
                "help": "Run server without auto-launching the default web browser",
            },
        }

    def handle_arguments(self, args, **kwargs):
        """
        Takes the arguments from the parser, and processes them into the needed map of key to dictionaries for the
        program. This will throw if there is an error.

        :param args: parsed args into a namespace
        :return: args namespace
        """
        return args


class BinaryDeployment(DetectionParser):
    """
    Parsing subclass used to read the arguments of the binary application. This derives functionality from a comm parser
    and represents the flight-side of the equation.
    """

    DESCRIPTION = "FPrime binary options"

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments necessary to run a binary deployment via the GDS"""
        return {
            **super().get_arguments(),
            **{
                ("-n", "--no-app"): {
                    "dest": "noapp",
                    "action": "store_true",
                    "default": False,
                    "help": "Do not run deployment binary. Overrides --app.",
                },
                ("--app",): {
                    "dest": "app",
                    "action": "store",
                    "required": False,
                    "type": str,
                    "help": "Path to app to run. Overrides automatic app detection.",
                },
                ("--application-arguments",): {
                    "dest": "application_arguments",
                    "nargs": "*",
                    "action": "extend",
                    "default": None,
                    "help": "Arguments to pass to the application binary, replacing the default -p/-a arguments. "
                    "Arguments starting with '-' must use the '--application-arguments=-x' form; a list in the "
                    "configuration file is passed through as-is.",
                },
            },
        }

    def handle_arguments(self, args, **kwargs):
        """
        Takes the arguments from the parser, and processes them into the needed map of key to dictionaries for the
        program. This will throw if there is an error.

        :param args: parsed arguments in namespace
        :return: args namespaces
        """
        # No app, stop processing now
        if args.noapp:
            return args
        args = super().handle_arguments(args, **kwargs)
        app_detected = not args.app
        args.app = Path(args.app) if args.app else Path(find_app(args.deployment))
        if not args.app.is_file():
            msg = f"F prime binary '{args.app}' does not exist or is not a file"
            raise ValueError(msg)
        # A deployment detected under another platform's directory is run only when its binary matches this host
        if (
            app_detected
            and getattr(args, "deployment_detected", False)
            and args.deployment.parent.name != platform.system()
            and self.elf_target(args.app) not in (None, self.elf_target(Path(sys.executable)))
        ):
            msg = (
                f"Deployment {args.deployment} was built for platform '{args.deployment.parent.name}': "
                f"'{args.app}' cannot run on this host. Run the GDS without the application using: --no-app, "
                "or choose another deployment using: --deployment"
            )
            raise ValueError(msg)
        return args

    @staticmethod
    def elf_target(path: Path):
        """Word size, byte order and machine fields of an ELF file, or None when path is not an ELF file"""
        try:
            with open(path, "rb") as file_handle:
                header = file_handle.read(20)
        except OSError:
            return None
        if len(header) < 20 or header[:4] != b"\x7fELF":
            return None
        return header[4:6], header[18:20]


class SearchArgumentsParser(ParserBase):
    """Parser for search arguments"""

    DESCRIPTION = "Searching and filtering options"

    def __init__(self, command_name: str) -> None:
        self.command_name = command_name

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments necessary to search through channels/events/commands"""
        return {
            ("--list",): {
                "dest": "is_printing_list",
                "action": "store_true",
                "help": f"list all possible {self.command_name[:-1]} types the current F Prime instance could produce, based on the {self.command_name} dictionary, sorted by {self.command_name[:-1]} type ID",
            },
            ("-i", "--ids"): {
                "dest": "ids",
                "action": "store",
                "required": False,
                "type": int,
                "nargs": "+",
                "help": f"only show {self.command_name} matching the given type ID(s) 'ID'; can provide multiple IDs to show all given types",
                "metavar": "ID",
            },
            ("-c", "--components"): {
                "dest": "components",
                "nargs": "+",
                "required": False,
                "type": str,
                "help": f"only show {self.command_name} from the given component name 'COMP'; can provide multiple components to show {self.command_name} from all components given",
                "metavar": "COMP",
            },
            ("-s", "--search"): {
                "dest": "search",
                "required": False,
                "type": str,
                "help": f'only show {self.command_name} whose name or output string exactly matches or contains the entire given string "STRING"',
            },
        }

    def handle_arguments(self, args, **kwargs):
        return args


class RetrievalArgumentsParser(ParserBase):
    """Parser for retrieval arguments"""

    DESCRIPTION = "Data retrieval options"

    def __init__(self, command_name: str) -> None:
        self.command_name = command_name

    def get_arguments(self) -> Dict[Tuple[str, ...], Dict[str, Any]]:
        """Return arguments to retrieve channels/events/commands in specific ways"""
        return {
            ("-t", "--timeout"): {
                "dest": "timeout",
                "action": "store",
                "required": False,
                "type": float,
                "help": f"wait at most SECONDS seconds for a single new {self.command_name[:-1]}, then exit (defaults to listening until the user exits via CTRL+C, and logging all {self.command_name})",
                "metavar": "SECONDS",
                "default": 0.0,
            },
            ("-j", "--json"): {
                "dest": "json",
                "action": "store_true",
                "required": False,
                "help": "returns response in JSON format",
            },
        }

    def handle_arguments(self, args, **kwargs):
        return args
