"""Main entry point for the X2Cscope application.

This module parses the command-line arguments, initializes the logging configuration,
and starts the pyX2Cscope app (window or web server).

It is used by ``python -m pyx2cscope``, by the ``pyx2cscope`` console script
(``pyx2cscope.__main__:main``) and by the standalone executable.
"""

import os
import sys

# When running as a PyInstaller executable, add a 'libs' folder (next to the
# executable) to sys.path so scripts can import packages installed there.
# Append rather than insert so bundled packages always take priority over libs/,
# preventing version conflicts (e.g. a newer NumPy in libs/ shadowing the bundled one).
if getattr(sys, "frozen", False):
    import site
    _libs_dir = os.path.join(os.path.dirname(sys.executable), "libs")
    os.makedirs(_libs_dir, exist_ok=True)
    # addsitedir appends to sys.path and processes .pth files.
    site.addsitedir(_libs_dir)

import logging

logging.basicConfig(level=logging.ERROR)

import argparse

import pyx2cscope
from pyx2cscope.utils import vscode

_EPILOG = """\
examples:
  pyX2Cscope -e my_elf.elf -p AUTO           open the app, connect via auto-detected serial port
  pyX2Cscope -e my_elf.elf -p COM3 -w        serve the app to browsers, connect via COM3
  pyX2Cscope -w --host 0.0.0.0 -wp 8080      reachable from other devices (they sign in with the password)
  pyX2Cscope --set-password                  set the password other computers sign in with
  pyX2Cscope --dashboard                     only the dashboard
  pyX2Cscope --dashboard motor.x2cd.json     only the dashboard, loaded from the file and connected
  pyX2Cscope --demo                          the demo dashboard on a simulated motor, no hardware needed
  pyX2Cscope --install scipy pandas          install packages for scripts (executable only)
  pyX2Cscope --vscode-task ../my_project     add a 'Run pyX2Cscope' task to the VS Code project

For documentation visit https://x2cscope.github.io/pyx2cscope/."""


def _early_install(argv: list) -> bool:
    """Handle --install before argparse, so the package names are not parsed as options.

    Args:
        argv: The command-line arguments without the program name.

    Returns:
        bool: True if --install was given and handled, False otherwise.
    """
    if "--install" not in argv:
        return False

    idx = argv.index("--install")
    packages = [p for p in argv[idx + 1:] if p != "--with-deps"]
    if not packages:
        print("--install requires at least one package name.")
        return True

    if not getattr(sys, "frozen", False):
        print("--install is intended for the standalone executable.")
        print(f"Use:  pip install {' '.join(packages)}")
        return True

    libs_dir = os.path.join(os.path.dirname(sys.executable), "libs")
    os.makedirs(libs_dir, exist_ok=True)
    print(f"Installing into: {libs_dir}")

    python = _find_matching_python()
    if python is None:
        ver = sys.version_info
        print(f"ERROR: Could not find Python {ver.major}.{ver.minor} on this system.")
        print("Install it from https://www.python.org/downloads/ then retry.")
        return True

    import subprocess
    print(f"Using Python: {python}")
    # --no-deps: skip pulling in packages already bundled in the exe (e.g. numpy).
    # Users can override with: pyX2Cscope --install scipy --with-deps
    cmd = [python, "-m", "pip", "install", "--target", libs_dir]
    if "--with-deps" not in argv:
        cmd.append("--no-deps")
    cmd += packages
    subprocess.run(cmd, check=False)
    return True


def _find_matching_python() -> str | None:
    """Find a system Python executable whose version matches the frozen bundle."""
    import glob
    import subprocess

    major, minor = sys.version_info.major, sys.version_info.minor
    tag = f"{major}.{minor}"

    # Candidates in order of preference.
    candidates = [
        # Versioned names on PATH (most reliable cross-platform).
        f"python{tag}",
        f"python{major}",
        "python",
        "python3",
        # Common Windows install locations.
        *glob.glob(
            f"C:/Users/*/AppData/Local/Programs/Python/Python{major}{minor}/python.exe"
        ),
        *glob.glob(f"C:/Python{major}{minor}/python.exe"),
        *glob.glob(f"C:/Program Files/Python{major}{minor}/python.exe"),
    ]

    for candidate in candidates:
        try:
            result = subprocess.run(
                [candidate, "-c",
                 f"import sys; v=sys.version_info; exit(0 if (v.major,v.minor)==({major},{minor}) else 1)"],
                capture_output=True,
                timeout=5, check=False,
            )
            if result.returncode == 0:
                return candidate
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
            continue
    return None


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser.

    Returns:
        argparse.ArgumentParser: The parser with all supported arguments.
    """
    parser = argparse.ArgumentParser(
        prog="pyX2Cscope",
        description="Microchip python implementation of X2Cscope and LNet protocol.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "-l",
        "--log-level",
        default="ERROR",
        type=str,
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Configure the logging level, ERROR is the default value.",
    )
    parser.add_argument(
        "-c", "--log-console", action="store_true", help="Output log to the console."
    )
    parser.add_argument(
        "-e",
        "--elf",
        help="Path to the elf-file (or YML/PKL export) of the firmware, i.e. -e my_elf.elf. "
        "Without it, the app opens the session of the last run.",
    )
    parser.add_argument(
        "-p",
        "--port",
        help="The serial port to be used, i.e. COM3 or /dev/ttyUSB0. "
        "Use AUTO to try every available serial port and connect to the first one with an LNet device. "
        "Together with an elf-file, the app connects at startup.",
    )
    parser.add_argument(
        "-w",
        "--web",
        action="store_true",
        help="Serve the app to browsers instead of opening a window (http://localhost:5000 by default).",
    )
    parser.add_argument(
        "--dashboard",
        nargs="?",
        const=True,
        default=False,
        metavar="DASHBOARD_FILE",
        help="Open only the dashboard (a window, or with -w the browser page /dashboard). With a dashboard file "
        "(.x2cd.json), load it and connect with its connection unless -e or --session is given.",
    )
    parser.add_argument(
        "--session",
        metavar="SESSION_FILE",
        help="Open this session file at start and connect.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Try the app without hardware: connect to a simulated motor drive and open the demo dashboard, "
        "which shows every widget type. With --dashboard FILE, that dashboard is opened instead. "
        "The demo files are copied to the folder 'demo' of the user configuration folder.",
    )
    parser.add_argument(
        "-wp",
        "--web-port",
        type=int,
        default="5000",
        help="Port of the web server, 5000 is the default value. Use together with -w.",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="localhost",
        help="Address of the web server, localhost is the default value. "
        "Use 0.0.0.0 to accept connections from other devices; they sign in with the password. Use together with -w. "
        "External access can also be switched on in the Settings view while the app runs.",
    )
    parser.add_argument(
        "--set-password",
        action="store_true",
        help="Ask for the password other computers sign in with, store it and exit "
        "(the same as in the Settings view of the app).",
    )
    parser.add_argument(
        "--root",
        action="append",
        metavar="FOLDER",
        help="Folder other computers may use in the built-in file browser (repeat for several). "
        "Default: the current folder. More folders are added in Settings; the folders of the files in "
        "use (ELF, session, dashboard, script) are shared too.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version="%(prog)s " + pyx2cscope.__version__,
    )

    # --install is handled by _early_install before parsing; it is declared here for the help output.
    install_group = parser.add_argument_group("standalone executable")
    install_group.add_argument(
        "--install",
        nargs="+",
        metavar="PACKAGE",
        help="Install Python packages into the libs folder next to the executable, "
        "so scripts can import them. Dependencies are not installed.",
    )
    install_group.add_argument(
        "--with-deps",
        action="store_true",
        help="Use together with --install to also install the dependencies of the packages.",
    )

    vscode_group = parser.add_argument_group("VS Code")
    vscode_group.add_argument(
        "--vscode-task",
        nargs="?",
        const=".",
        metavar="PROJECT_DIR",
        help="Add a 'Run pyX2Cscope' task to .vscode/tasks.json of an MPLAB VS Code project "
        "(default: current folder) and exit. The ELF file is taken from .vscode/<project>.mplab.json. "
        "The options -p, -w, -wp and --host given here are used in the task, the port defaults to AUTO.",
    )

    return parser


def parse_arguments(argv: list | None = None) -> argparse.Namespace:
    """Parse the command-line arguments.

    For a complete list of arguments, execute python -m pyx2cscope --help

    Args:
        argv: The arguments to parse without the program name. Defaults to sys.argv[1:].

    Returns:
        argparse.Namespace: The arguments.
    """
    return build_parser().parse_args(argv)


def _task_gui_args(k_args: argparse.Namespace) -> list:
    """Return the pyX2Cscope arguments to store in the VS Code task.

    Args:
        k_args: The parsed command-line arguments.

    Returns:
        list: The arguments, e.g. ["-p", "AUTO", "-w"].
    """
    defaults = build_parser().parse_args([])
    args = ["-p", k_args.port or vscode.DEFAULT_PORT]
    if k_args.web:
        args.append("-w")
    if k_args.web_port != defaults.web_port:
        args += ["-wp", str(k_args.web_port)]
    if k_args.host != defaults.host:
        args += ["--host", k_args.host]
    return args


def _create_vscode_task(k_args: argparse.Namespace):
    """Write the VS Code task and report the result.

    Args:
        k_args: The parsed command-line arguments.

    Raises:
        SystemExit: If the task cannot be created.
    """
    try:
        tasks_file, tasks = vscode.write_vscode_tasks(k_args.vscode_task, _task_gui_args(k_args))
    except (vscode.VSCodeTaskError, OSError) as e:
        raise SystemExit(f"ERROR: {e}") from e
    print(f"Updated {tasks_file}")
    for task in tasks:
        print(f"  {task['label']}: {task['command']} {' '.join(task['args'])}")
    print("Run it in VS Code with Terminal > Run Task.")


def main(argv: list | None = None):
    """Run pyX2Cscope from the command line.

    Args:
        argv: The arguments without the program name. Defaults to sys.argv[1:].
    """
    argv = sys.argv[1:] if argv is None else argv
    if _early_install(argv):
        return

    args = parse_arguments(argv)
    if args.demo and (args.elf or args.port or args.session):
        build_parser().error("--demo uses the simulated target: it cannot be combined with -e, -p or --session")
    if args.vscode_task is not None:
        _create_vscode_task(args)
        return

    logging.root.handlers.clear()
    pyx2cscope.set_logger(level=args.log_level, console=args.log_console)
    if args.set_password:
        from pyx2cscope.app import launcher

        raise SystemExit(launcher.set_password_interactive())
    _start_app(args)


def _start_app(args: argparse.Namespace):
    """Open the app window, or serve the app to browsers with -w.

    Args:
        args: The parsed command-line arguments.

    Raises:
        SystemExit: If the packages of the app are not installed.
    """
    from pyx2cscope.app import launcher

    dashboard = bool(args.dashboard) or args.demo
    dashboard_file = args.dashboard if isinstance(args.dashboard, str) else None
    if args.web:
        launcher.run_server(host=args.host, port=args.web_port, roots=args.root, elf=args.elf,
                            serial_port=args.port, session=args.session, dashboard=dashboard,
                            dashboard_file=dashboard_file, demo=args.demo)
    else:
        launcher.run_desktop(elf=args.elf, serial_port=args.port, session=args.session, dashboard=dashboard,
                             dashboard_file=dashboard_file, demo=args.demo)


if __name__ == "__main__":
    main()
