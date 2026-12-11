"""Unit tests for CLI argument parsing and execution modes.

Tests cover:
- Argument parsing with the parser defined in pyx2cscope.__main__
- Help output, including the serial AUTO port and the --install option
- Version flag (end-to-end via subprocess)
- App window (default), web server (-w), dashboard (--dashboard)
- main() entry point used by the pyx2cscope console script
- Logging configuration
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

import pyx2cscope
from pyx2cscope import __main__ as cli

WEB_PORT_DEFAULT = 5000
WEB_PORT_CUSTOM = 8080
ARGPARSE_ERROR = 2


def _create_argument_parser():
    """Return the argument parser used by pyx2cscope.__main__."""
    return cli.build_parser()


def _run_cli(*args):
    """Run python -m pyx2cscope with the given arguments and return the completed process."""
    return subprocess.run(
        [sys.executable, "-m", "pyx2cscope", *args],
        capture_output=True,
        text=True,
        timeout=30, check=False,
    )


@pytest.fixture
def launcher(mocker):
    """Replace the app launcher: nothing opens, the calls are recorded."""
    return SimpleLauncher(mocker.patch("pyx2cscope.app.launcher.run_desktop"),
                          mocker.patch("pyx2cscope.app.launcher.run_server"))


class SimpleLauncher:
    """The two mocked launch functions."""

    def __init__(self, desktop, server):
        """Keep the mocks."""
        self.desktop = desktop
        self.server = server


class TestCLIArgumentParsing:
    """Tests for CLI argument parsing."""

    def test_parse_default_arguments(self):
        """Test default argument values."""
        args = cli.parse_arguments([])

        assert args.web is False
        assert args.dashboard is False
        assert args.web_port == WEB_PORT_DEFAULT
        assert args.host == "localhost"
        assert args.elf is None and args.port is None and args.set_password is False and args.demo is False
        assert args.log_level == "ERROR"

    def test_parse_web_mode_with_port_host_roots(self):
        """Test the options of the web server."""
        args = cli.parse_arguments(["-w", "-wp", str(WEB_PORT_CUSTOM), "--host", "0.0.0.0",
                                    "--root", "a", "--root", "b"])

        assert args.web is True
        assert args.web_port == WEB_PORT_CUSTOM
        assert args.host == "0.0.0.0"
        assert args.root == ["a", "b"]

    def test_parse_elf_port_and_session(self, elf_file_path):
        """Test -e, -p and --session."""
        args = cli.parse_arguments(["-e", elf_file_path, "-p", "AUTO", "--session", "x.x2cs.json"])

        assert args.elf == elf_file_path
        assert args.port == "AUTO"
        assert args.session == "x.x2cs.json"

    def test_parse_log_options(self):
        """Test -l and -c."""
        args = cli.parse_arguments(["-l", "DEBUG", "-c"])

        assert args.log_level == "DEBUG"
        assert args.log_console is True

    def test_removed_qt_flag_is_an_error(self):
        """The Qt GUI is gone: -q and unknown options are rejected."""
        for argv in (["-q"], ["--app"], ["--unknown-arg", "value"]):
            with pytest.raises(SystemExit) as exc:
                cli.parse_arguments(argv)
            assert exc.value.code == ARGPARSE_ERROR


class TestCLIVersionFlag:
    """Tests for version flag via subprocess."""

    def test_version_flag_short(self):
        """Test -v flag shows version."""
        result = _run_cli("-v")

        assert result.returncode == 0
        assert pyx2cscope.__version__ in result.stdout

    def test_version_flag_long(self):
        """Test --version flag shows version."""
        result = _run_cli("--version")

        assert result.returncode == 0
        assert pyx2cscope.__version__ in result.stdout


class TestCLIHelpFlag:
    """Tests for help flag via subprocess."""

    def test_help_flag(self):
        """Test -h and --help show the options."""
        for flag in ("-h", "--help"):
            result = _run_cli(flag)

            assert result.returncode == 0
            assert "pyX2Cscope" in result.stdout
            for option in ("--web", "--elf", "--dashboard", "--set-password"):
                assert option in result.stdout

    def test_help_describes_auto_port_and_install(self):
        """Test the help text describes the AUTO serial port detection, --install and --with-deps."""
        help_text = _create_argument_parser().format_help()

        assert "AUTO" in help_text
        assert "--install" in help_text
        assert "--with-deps" in help_text


class TestCLIInstall:
    """Tests for the --install option."""

    def test_install_outside_executable_prints_pip_hint(self):
        """Test --install outside the standalone executable points to pip and exits."""
        result = _run_cli("--install", "scipy")

        assert result.returncode == 0
        assert "pip install scipy" in result.stdout

    def test_install_without_packages(self):
        """Test --install without package names prints an error message."""
        result = _run_cli("--install")

        assert result.returncode == 0
        assert "requires at least one package" in result.stdout

    def test_install_does_not_start_the_app(self, launcher):
        """Test main() returns after handling --install without starting the app."""
        cli.main(["--install", "scipy"])

        launcher.desktop.assert_not_called()
        launcher.server.assert_not_called()


class TestCLIExecutionModes:
    """Tests for the window, the web server and the dashboard."""

    def test_window_by_default(self, launcher):
        """Without options the app window opens."""
        cli.main([])

        launcher.desktop.assert_called_once_with(elf=None, serial_port=None, session=None, dashboard=False,
                                                 dashboard_file=None, demo=False)
        launcher.server.assert_not_called()

    def test_web_server_with_w_flag(self, launcher):
        """-w serves the app with the web options."""
        cli.main(["-w", "-wp", str(WEB_PORT_CUSTOM), "--host", "0.0.0.0", "--root", "a"])

        kwargs = launcher.server.call_args.kwargs
        assert kwargs["host"] == "0.0.0.0" and kwargs["port"] == WEB_PORT_CUSTOM
        assert kwargs["roots"] == ["a"]
        launcher.desktop.assert_not_called()

    def test_set_password_does_not_start_the_app(self, launcher, mocker):
        """--set-password asks for the password, stores it and exits."""
        ask = mocker.patch("pyx2cscope.app.launcher.set_password_interactive", return_value=0)

        with pytest.raises(SystemExit) as exc:
            cli.main(["--set-password"])

        assert exc.value.code == 0
        ask.assert_called_once()
        launcher.desktop.assert_not_called()
        launcher.server.assert_not_called()

    def test_dashboard(self, launcher):
        """--dashboard opens the dashboard window, with -w the dashboard page."""
        cli.main(["--dashboard"])
        assert launcher.desktop.call_args.kwargs["dashboard"] is True
        assert launcher.desktop.call_args.kwargs["dashboard_file"] is None
        cli.main(["--dashboard", "-w"])
        assert launcher.server.call_args.kwargs["dashboard"] is True

    def test_dashboard_file(self, launcher):
        """--dashboard <file> opens the dashboard and loads the file."""
        cli.main(["--dashboard", "motor.x2cd.json"])
        kwargs = launcher.desktop.call_args.kwargs
        assert kwargs["dashboard"] is True
        assert kwargs["dashboard_file"] == "motor.x2cd.json"
        cli.main(["-w", "--dashboard", "motor.x2cd.json"])
        assert launcher.server.call_args.kwargs["dashboard_file"] == "motor.x2cd.json"

    def test_demo(self, launcher):
        """--demo opens the dashboard on the simulated target, also with a dashboard file and in the browser."""
        cli.main(["--demo"])
        kwargs = launcher.desktop.call_args.kwargs
        assert kwargs["demo"] is True and kwargs["dashboard"] is True and kwargs["dashboard_file"] is None
        cli.main(["--demo", "--dashboard", "motor.x2cd.json"])
        assert launcher.desktop.call_args.kwargs["dashboard_file"] == "motor.x2cd.json"
        cli.main(["--demo", "-w"])
        assert launcher.server.call_args.kwargs["demo"] is True
        assert launcher.server.call_args.kwargs["dashboard"] is True

    @pytest.mark.parametrize("option", [["-e", "app.elf"], ["-p", "COM3"], ["--session", "s.json"]])
    def test_demo_rejects_a_real_connection(self, launcher, option, capsys):
        """--demo cannot be combined with the options of a real target."""
        with pytest.raises(SystemExit) as exc:
            cli.main(["--demo", *option])
        assert exc.value.code == ARGPARSE_ERROR
        assert "--demo" in capsys.readouterr().err
        launcher.desktop.assert_not_called()

    def test_elf_port_and_session_forwarded(self, launcher, elf_file_path):
        """-e, -p and --session go to the app."""
        cli.main(["-e", elf_file_path, "-p", "AUTO", "--session", "s.x2cs.json"])

        kwargs = launcher.desktop.call_args.kwargs
        assert kwargs["elf"] == elf_file_path
        assert kwargs["serial_port"] == "AUTO"
        assert kwargs["session"] == "s.x2cs.json"

    def test_config_ini_is_not_used(self, launcher, mocker):
        """The app restores its own last session; the ELF file of config.ini is not forced on it."""
        mocker.patch("pyx2cscope.utils.get_elf_file_path", return_value="from_config.elf")

        cli.main([])

        assert launcher.desktop.call_args.kwargs["elf"] is None


class TestCLIEntryPoint:
    """Tests for the pyx2cscope console script entry point."""

    def test_console_script_target_exists(self):
        """Test the [project.scripts] entry point refers to a callable main()."""
        # tomllib is only available from Python 3.11, so read the entry with a regex
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        match = re.search(r'^pyx2cscope\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
        assert match, "pyx2cscope console script not found in pyproject.toml"

        module_name, func_name = match.group(1).split(":")
        assert module_name == "pyx2cscope.__main__"
        assert callable(getattr(cli, func_name))

    def test_import_does_not_start_the_app(self, launcher):
        """Test importing pyx2cscope.__main__ does not run the application."""
        import importlib

        importlib.reload(cli)

        launcher.desktop.assert_not_called()
        launcher.server.assert_not_called()


class TestCLILogging:
    """Tests for CLI logging configuration."""

    def test_set_logger_called_with_level(self, mocker, launcher):
        """Test that main() configures the logger with the given level."""
        mock_set_logger = mocker.patch("pyx2cscope.set_logger")

        cli.main(["-l", "DEBUG", "-c"])

        mock_set_logger.assert_called_once_with(level="DEBUG", console=True)

    def test_log_levels_valid(self):
        """Test all valid log levels are accepted."""
        for level in ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]:
            assert cli.parse_arguments(["-l", level]).log_level == level

    def test_invalid_log_level_rejected(self):
        """Test invalid log level is rejected."""
        with pytest.raises(SystemExit):
            cli.parse_arguments(["-l", "INVALID"])
