"""Tests for configuration-file handling in fprime_gds.executables.cli"""

import argparse
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from fprime_gds.executables.cli import (
    BinaryDeployment,
    ConfigDrivenParser,
    DetectionParser,
    GdsParser,
    MiddleWareParser,
)


class TestFlattenOptions(unittest.TestCase):
    """flatten_options turns configured options into command line tokens"""

    def test_none_and_scalars(self):
        self.assertEqual(ConfigDrivenParser.flatten_options(None), [])
        self.assertEqual(
            ConfigDrivenParser.flatten_options(
                {"gui": "none", "port": 50000, "noapp": None}
            ),
            ["--gui", "none", "--port", "50000", "--noapp"],
        )

    def test_list_for_store_option_is_unchanged(self):
        self.assertEqual(
            ConfigDrivenParser.flatten_options(
                {"zmq-transport": ["ipc:///a", "ipc:///b"]}
            ),
            ["--zmq-transport", "ipc:///a", "ipc:///b"],
        )

    def test_list_for_extend_option_uses_equals_form(self):
        self.assertEqual(
            ConfigDrivenParser.flatten_options(
                {
                    "application-arguments": [
                        "-p",
                        50000,
                        "-a",
                        "0.0.0.0",
                        "-k",
                        "sdls.key",
                    ]
                },
                {"--application-arguments"},
            ),
            [
                "--application-arguments=-p",
                "--application-arguments=50000",
                "--application-arguments=-a",
                "--application-arguments=0.0.0.0",
                "--application-arguments=-k",
                "--application-arguments=sdls.key",
            ],
        )

    def test_scalar_for_extend_option_uses_equals_form(self):
        self.assertEqual(
            ConfigDrivenParser.flatten_options(
                {"application-arguments": "-k"}, {"--application-arguments"}
            ),
            ["--application-arguments=-k"],
        )


class TestApplicationArguments(unittest.TestCase):
    """--application-arguments accepts dash-prefixed values from the configuration file"""

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)

    def parse(self, config, *cli):
        config_path = Path(self.tempdir.name) / "fprime-gds.yml"
        config_path.write_text(yaml.safe_dump({"command-line-options": config}))
        namespace, _, remaining = ConfigDrivenParser.parse_known_args(
            [BinaryDeployment, GdsParser, MiddleWareParser],
            arguments=["--config", str(config_path), "--no-app", *cli],
        )
        return namespace, remaining

    def test_config_list_with_dash_values(self):
        expected = ["-p", "50000", "-a", "0.0.0.0", "-k", "sdls.key"]
        namespace, remaining = self.parse({"application-arguments": expected})
        self.assertEqual(namespace.application_arguments, expected)
        self.assertEqual(remaining, [])

    def test_config_list_with_dash_values_does_not_disturb_other_options(self):
        namespace, _ = self.parse(
            {"application-arguments": ["-p", "50000"], "gui-port": 6000, "gui": "none"}
        )
        self.assertEqual(namespace.application_arguments, ["-p", "50000"])
        self.assertEqual(namespace.gui_port, "6000")
        self.assertEqual(namespace.gui, "none")

    def test_unset_defaults_to_none(self):
        namespace, _ = self.parse({"gui": "none"})
        self.assertIsNone(namespace.application_arguments)

    def test_cli_plain_values(self):
        namespace, remaining = self.parse({}, "--application-arguments", "foo", "bar")
        self.assertEqual(namespace.application_arguments, ["foo", "bar"])
        self.assertEqual(remaining, [])

    def test_cli_equals_form_with_dash_values(self):
        namespace, remaining = self.parse(
            {},
            "--application-arguments=-p",
            "--application-arguments=50000",
            "--gui",
            "none",
        )
        self.assertEqual(namespace.application_arguments, ["-p", "50000"])
        self.assertEqual(remaining, [])

    def test_cli_extends_config(self):
        namespace, _ = self.parse(
            {"application-arguments": ["-p", "50000"]}, "--application-arguments=-k"
        )
        self.assertEqual(namespace.application_arguments, ["-p", "50000", "-k"])


class TestConfigDrivenParserDefaultConfiguration(unittest.TestCase):
    """Tests for ConfigDrivenParser's (global) default configuration resolution

    Covers get_default_configuration()/set_default_configuration() precedence (-c/--config >
    FPRIME_GDS_CONFIG_PATH > built-in default), and that set_default_configuration() does not
    mutate os.environ (so child processes still see the original variable).
    """

    def setUp(self):
        # Snapshot/restore ConfigDrivenParser's class-level state so tests don't leak into each other.
        self._orig_default_path = ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH
        self._orig_explicit = ConfigDrivenParser._DEFAULT_CONFIGURATION_EXPLICIT

    def tearDown(self):
        ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH = self._orig_default_path
        ConfigDrivenParser._DEFAULT_CONFIGURATION_EXPLICIT = self._orig_explicit

    def test_default_configuration_without_env_var(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV, None)
            self.assertEqual(
                ConfigDrivenParser.get_default_configuration(),
                Path("fprime-gds.yml"),
            )

    def test_env_var_overrides_built_in_default(self):
        with mock.patch.dict(
            os.environ,
            {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: "/tmp/custom.yml"},
        ):
            self.assertEqual(
                ConfigDrivenParser.get_default_configuration(), Path("/tmp/custom.yml")
            )

    def test_empty_env_var_is_treated_as_unset(self):
        # Must not resolve to Path(""), i.e. the current working directory.
        with mock.patch.dict(
            os.environ, {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: ""}
        ):
            self.assertEqual(
                ConfigDrivenParser.get_default_configuration(),
                ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH,
            )

    def test_set_default_configuration_wins_over_env_var(self):
        with mock.patch.dict(
            os.environ,
            {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: "/tmp/from-env.yml"},
        ):
            ConfigDrivenParser.set_default_configuration(Path("/tmp/explicit.yml"))
            self.assertEqual(
                ConfigDrivenParser.get_default_configuration(),
                Path("/tmp/explicit.yml"),
            )
            # Must not mutate the environment (child processes still see the original variable).
            self.assertEqual(
                os.environ[ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV],
                "/tmp/from-env.yml",
            )

    def test_set_default_configuration_none_ignores_env_var(self):
        with mock.patch.dict(
            os.environ,
            {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: "/tmp/from-env.yml"},
        ):
            ConfigDrivenParser.set_default_configuration(None)
            self.assertIsNone(ConfigDrivenParser.get_default_configuration())


class TestConfigDrivenParserHandleArguments(unittest.TestCase):
    """Tests for ConfigDrivenParser.handle_arguments()'s explicit-configuration detection

    Must use the `arguments` passed to the parser, not sys.argv (callers like the pytest fixture
    in pytest_integration.py parse an argument list that differs from pytest's own sys.argv), and
    must agree with get_default_configuration() on whether set_default_configuration() has
    overridden the environment variable.
    """

    def setUp(self):
        self._orig_default_path = ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH
        self._orig_explicit = ConfigDrivenParser._DEFAULT_CONFIGURATION_EXPLICIT

    def tearDown(self):
        ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH = self._orig_default_path
        ConfigDrivenParser._DEFAULT_CONFIGURATION_EXPLICIT = self._orig_explicit

    def _make_args(self, config_path):
        return argparse.Namespace(
            config=Path(config_path) if config_path is not None else None
        )

    def test_missing_config_not_explicit_is_ignored(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV, None)
            args = self._make_args("does-not-exist.yml")
            result = ConfigDrivenParser().handle_arguments(
                args, arguments=["--foo", "bar"]
            )
            self.assertEqual(result.config_values, {})

    def test_missing_config_explicit_via_arguments_raises(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV, None)
            args = self._make_args("does-not-exist.yml")
            with self.assertRaises(ValueError):
                ConfigDrivenParser().handle_arguments(
                    args, arguments=["--config", "does-not-exist.yml"]
                )

    def test_missing_config_explicit_via_env_var_raises(self):
        # Must fail loudly rather than silently falling back to built-in defaults.
        with mock.patch.dict(
            os.environ,
            {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: "does-not-exist.yml"},
        ):
            args = self._make_args("does-not-exist.yml")
            with self.assertRaises(ValueError):
                ConfigDrivenParser().handle_arguments(args, arguments=["--foo", "bar"])

    def test_env_var_ignored_after_set_default_configuration_none(self):
        # A stale env var must not be treated as explicit (args.config is None here, so
        # args.config.exists() would crash).
        with mock.patch.dict(
            os.environ,
            {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: "/nonexistent.yml"},
        ):
            ConfigDrivenParser.set_default_configuration(None)
            args = self._make_args(None)
            result = ConfigDrivenParser().handle_arguments(
                args, arguments=["--foo", "bar"]
            )
            self.assertEqual(result.config_values, {})

    def test_env_var_ignored_after_set_default_configuration_override(self):
        with mock.patch.dict(
            os.environ,
            {ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV: "/nonexistent-env.yml"},
        ):
            with tempfile.TemporaryDirectory() as tmp_dir:
                override_path = Path(tmp_dir) / "override.yml"
                override_path.write_text("command-line-options:\n  logs: /tmp/logs\n")
                ConfigDrivenParser.set_default_configuration(override_path)
                args = self._make_args(override_path)
                result = ConfigDrivenParser().handle_arguments(
                    args, arguments=["--foo", "bar"]
                )
        self.assertEqual(
            result.config_values, {"command-line-options": {"logs": "/tmp/logs"}}
        )

    def test_sys_argv_is_not_consulted(self):
        # A driving tool's own sys.argv (e.g. pytest's `-c pytest.ini`) must not be mistaken
        # for an explicit --config to this parser.
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ConfigDrivenParser.DEFAULT_CONFIGURATION_PATH_ENV, None)
            args = self._make_args("does-not-exist.yml")
            with mock.patch("sys.argv", ["pytest", "-c", "pytest.ini"]):
                result = ConfigDrivenParser().handle_arguments(
                    args, arguments=["--foo", "bar"]
                )
            self.assertEqual(result.config_values, {})

    def test_existing_config_file_is_loaded(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "config.yml"
            config_path.write_text("command-line-options:\n  logs: /tmp/logs\n")
            args = self._make_args(str(config_path))
            result = ConfigDrivenParser().handle_arguments(
                args, arguments=["--config", str(config_path)]
            )
            self.assertEqual(
                result.config_values, {"command-line-options": {"logs": "/tmp/logs"}}
            )


class TestDeploymentDetection(unittest.TestCase):
    """Tests for detecting the deployment from the current directory and the project's build-artifacts"""

    HOST = "Linux"
    HOST_ELF = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00"
    CROSS_ELF = b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\x00"

    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.project = Path(temporary_directory.name).resolve() / "project"
        self.artifacts = self.project / "build-artifacts"
        self.make_project(self.project)
        self.addCleanup(os.chdir, os.getcwd())
        python = self.project / "python"
        python.write_bytes(self.HOST_ELF)
        for patch in (
            mock.patch("fprime_gds.executables.cli.platform.system", return_value=self.HOST),
            mock.patch.object(sys, "executable", str(python)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def make_project(path):
        path.mkdir(parents=True)
        (path / "settings.ini").write_text("[fprime]\nframework_path: .\n")

    @staticmethod
    def make_deployment(path, app=b"#!/bin/sh\n"):
        for name in ("bin", "lib", "dict"):
            (path / name).mkdir(parents=True)
        (path / "bin" / "App").write_bytes(app)
        return path

    @staticmethod
    def register_deployment(directory, arguments="SOURCES Main.cpp"):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "CMakeLists.txt").write_text(f"register_fprime_deployment(\n    {arguments}\n)\n")
        return directory

    def detect(self, directory, parser=DetectionParser, **arguments):
        """Run the parser in directory, returning the handled arguments and what was printed"""
        directory.mkdir(parents=True, exist_ok=True)
        os.chdir(directory)
        args = argparse.Namespace(**{"deployment": None, "noapp": False, "app": None, **arguments})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            args = parser().handle_arguments(args)
        return args, output.getvalue()

    def assert_detection_fails(self, directory, *expected, parser=DetectionParser, **arguments):
        with self.assertRaises(Exception) as context:
            self.detect(directory, parser, **arguments)
        self.assertNotIsInstance(context.exception, AssertionError)
        for text in expected:
            self.assertIn(str(text), str(context.exception))

    def test_cross_compiled_deployment_is_found_in_its_directory(self):
        self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        flight = self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment")
        args, output = self.detect(self.project / "FlightDeployment")
        self.assertEqual(args.deployment, flight)
        self.assertIn(str(flight), output)
        self.assertIn("aarch64-linux", output)

    def test_host_deployment_is_found_in_its_directory(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment")
        args, _ = self.detect(self.project / "SimDeployment")
        self.assertEqual(args.deployment, sim)

    def test_unbuilt_deployment_directory_does_not_use_another_deployment(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        directory = self.project / "NewDeployment"
        directory.mkdir()
        (directory / "CMakeLists.txt").write_text("register_fprime_deployment(SOURCES Main.cpp)\n")
        self.assert_detection_fails(directory, "NewDeployment", sim, "--deployment")

    def test_other_directory_uses_single_deployment(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        directory = self.project / "SimDeployment" / "test" / "int"
        directory.mkdir(parents=True)
        (directory / "CMakeLists.txt").write_text("register_fprime_module()\n")
        args, _ = self.detect(directory)
        self.assertEqual(args.deployment, sim)

    def test_project_root_uses_single_deployment(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment")
        (self.project / "CMakeLists.txt").write_text("register_fprime_deployment(SOURCES Main.cpp)\n")
        args, _ = self.detect(self.project)
        self.assertEqual(args.deployment, sim)

    def test_project_root_with_multiple_deployments_fails(self):
        self.make_deployment(self.artifacts / self.HOST / "A")
        self.make_deployment(self.artifacts / self.HOST / "B")
        self.assert_detection_fails(self.project, "Multiple deployments found", "--deployment")

    def test_explicit_deployment_is_unchanged(self):
        self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        args, output = self.detect(self.project / "FlightDeployment", deployment="some/where")
        self.assertEqual(args.deployment, Path("some/where"))
        self.assertEqual(output, "")

    def test_old_layout_uses_platform_directory(self):
        self.make_deployment(self.artifacts / self.HOST)
        args, _ = self.detect(self.project)
        self.assertEqual(args.deployment, self.artifacts / self.HOST)

    def test_missing_host_platform_fails(self):
        self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment")
        self.assert_detection_fails(self.project, "does not exist. Make sure to build.")

    def test_same_name_prefers_host_and_reports_other_platforms(self):
        host = self.make_deployment(self.artifacts / self.HOST / "FlightDeployment")
        self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment")
        self.make_deployment(self.artifacts / "arm-hf-linux" / "FlightDeployment")
        args, output = self.detect(self.project / "FlightDeployment")
        self.assertEqual(args.deployment, host)
        self.assertIn(str(host), output)
        self.assertIn("aarch64-linux, arm-hf-linux", output)

    def test_same_name_on_several_other_platforms_fails(self):
        first = self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment")
        second = self.make_deployment(self.artifacts / "arm-hf-linux" / "FlightDeployment")
        self.assert_detection_fails(self.project / "FlightDeployment", f"{first}, {second}", "--deployment")

    def test_deployment_folder_as_its_own_project(self):
        flight_project = self.project / "FlightDeployment"
        sim_project = self.project / "SimDeployment"
        self.make_project(flight_project)
        self.make_project(sim_project)
        flight = self.make_deployment(flight_project / "build-artifacts" / "aarch64-linux" / "FlightDeployment")
        sim = self.make_deployment(sim_project / "build-artifacts" / self.HOST / "SimDeployment")
        self.assertEqual(self.detect(flight_project)[0].deployment, flight)
        self.assertEqual(self.detect(sim_project)[0].deployment, sim)
        self.assertEqual(self.detect(sim_project / "Top")[0].deployment, sim)

    def test_nested_deployment_is_named_after_its_path(self):
        nested = self.make_deployment(self.artifacts / self.HOST / "Deployments_NestedSim")
        directory = self.register_deployment(self.project / "Deployments" / "NestedSim")
        args, _ = self.detect(directory)
        self.assertEqual(args.deployment, nested)
        args, _ = self.detect(directory, BinaryDeployment)
        self.assertEqual(args.app, nested / "bin" / "App")

    def test_nested_cross_compiled_deployment_is_found(self):
        self.make_deployment(self.artifacts / self.HOST / "Deployments_NestedSim")
        flight = self.make_deployment(self.artifacts / "aarch64-linux" / "Deployments_Flight", self.CROSS_ELF)
        directory = self.register_deployment(self.project / "Deployments" / "Flight")
        args, output = self.detect(directory)
        self.assertEqual(args.deployment, flight)
        self.assertIn("aarch64-linux", output)
        self.assert_detection_fails(directory, flight, "--no-app", parser=BinaryDeployment)

    def test_nested_deployment_is_preferred_to_top_level_of_same_folder_name(self):
        top = self.make_deployment(self.artifacts / self.HOST / "Flight")
        nested = self.make_deployment(self.artifacts / "aarch64-linux" / "Deployments_Flight")
        self.assertEqual(self.detect(self.project / "Deployments" / "Flight")[0].deployment, nested)
        self.assertEqual(self.detect(self.project / "Flight")[0].deployment, top)

    def test_nested_deployment_is_named_from_the_nearest_build_root(self):
        library = self.project / "lib" / "mission"
        (self.project / "settings.ini").write_text("[fprime]\nframework_path: .\nlibrary_locations: lib/mission\n")
        directory = self.register_deployment(library / "Deployments" / "Flight")
        self.make_deployment(self.artifacts / self.HOST / "lib_mission_Deployments_Flight")
        flight = self.make_deployment(self.artifacts / self.HOST / "Deployments_Flight")
        self.assertEqual(self.detect(directory)[0].deployment, flight)

    def test_explicitly_named_deployment_is_found(self):
        self.make_deployment(self.artifacts / self.HOST / "Deployments_Flight")
        named = self.make_deployment(self.artifacts / "aarch64-linux" / "MyName")
        directory = self.register_deployment(self.project / "Deployments" / "Flight", "MyName SOURCES Main.cpp")
        self.assertEqual(self.detect(directory)[0].deployment, named)

    def test_explicitly_named_unbuilt_deployment_fails(self):
        other = self.make_deployment(self.artifacts / self.HOST / "Flight")
        directory = self.register_deployment(self.project / "Flight", "MyName SOURCES Main.cpp")
        self.assert_detection_fails(directory, "'MyName'", other, "--deployment")

    def test_undeterminable_name_uses_single_deployment_and_reports_it(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        directory = self.register_deployment(self.project / "Flight", "${DEPLOYMENT_NAME} SOURCES Main.cpp")
        args, output = self.detect(directory)
        self.assertEqual(args.deployment, sim)
        self.assertIn(f"Using {sim}", output)

    def test_nested_unbuilt_deployment_fails_naming_what_was_looked_for(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "Deployments_NestedSim")
        directory = self.register_deployment(self.project / "Deployments" / "New")
        self.assert_detection_fails(directory, "'Deployments_New', 'New'", sim, "--deployment")

    def test_app_of_detected_cross_compiled_deployment_is_not_run(self):
        flight = self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment", self.CROSS_ELF)
        directory = self.project / "FlightDeployment"
        self.assert_detection_fails(directory, flight, "aarch64-linux", "--no-app", parser=BinaryDeployment)
        # The dictionary parser may have detected the deployment first
        args, _ = self.detect(directory)
        self.assert_detection_fails(directory, "--no-app", parser=BinaryDeployment, **vars(args))

    def test_cross_compiled_deployment_without_app_is_accepted(self):
        self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment", self.CROSS_ELF)
        args, _ = self.detect(self.project / "FlightDeployment", BinaryDeployment, noapp=True)
        self.assertIsNone(args.app)

    def test_app_matching_the_host_is_run_from_another_platform_directory(self):
        flight = self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment", self.HOST_ELF)
        args, _ = self.detect(self.project / "FlightDeployment", BinaryDeployment)
        self.assertEqual(args.app, flight / "bin" / "App")

    def test_explicit_deployment_or_app_is_not_checked(self):
        flight = self.make_deployment(self.artifacts / "aarch64-linux" / "FlightDeployment", self.CROSS_ELF)
        app = flight / "bin" / "App"
        args, _ = self.detect(self.project, BinaryDeployment, deployment=str(flight))
        self.assertEqual(args.app, app)
        args, _ = self.detect(self.project / "FlightDeployment", BinaryDeployment, app=str(app))
        self.assertEqual(args.app, app)

    def test_host_deployment_app_is_found(self):
        sim = self.make_deployment(self.artifacts / self.HOST / "SimDeployment")
        args, _ = self.detect(self.project / "SimDeployment", BinaryDeployment)
        self.assertEqual(args.app, sim / "bin" / "App")


if __name__ == "__main__":
    unittest.main()
