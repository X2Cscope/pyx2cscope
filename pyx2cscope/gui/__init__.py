"""This module serves as the entry point for launching the various graphical user interfaces (GUIs).

It provides functions to start either the Qt-based desktop GUI or the web-based GUI server.
The GUIs are optional: ``pip install pyx2cscope`` installs the library only. Install the extra
``pyx2cscope[qt]`` for the desktop GUI, ``pyx2cscope[web]`` for the web GUI, or ``pyx2cscope[gui]`` for both.

Functions
---------
- execute_qt(*args, **kwargs): Launches the default Qt GUI interface for X2Cscope.
- execute_web(*args, **kwargs): Starts the web server for the web-based GUI.

Typical usage example:

    from pyx2cscope.gui import execute_qt, execute_web

    # To launch the Qt GUI:
    execute_qt()

    # To launch the web GUI:
    execute_web()

"""

import importlib.util

# Packages each GUI needs (import names) and the extra that installs them
GUI_REQUIREMENTS = {
    "qt": ("PyQt5", "pyqtgraph", "numpy"),
    "web": ("flask", "flask_socketio"),
}


def missing_packages(gui: str) -> list:
    """Return the packages of a GUI that are not installed.

    Args:
        gui: The GUI name, ``"qt"`` or ``"web"``.

    Returns:
        list: The import names of the missing packages, empty if the GUI can run.
    """
    return [name for name in GUI_REQUIREMENTS[gui] if importlib.util.find_spec(name) is None]


def _require(gui: str):
    """Stop with an install hint if the packages of a GUI are missing.

    Args:
        gui: The GUI name, ``"qt"`` or ``"web"``.

    Raises:
        SystemExit: If a required package is not installed.
    """
    missing = missing_packages(gui)
    if missing:
        verb = "is" if len(missing) == 1 else "are"
        raise SystemExit(
            f"The {gui} GUI needs {', '.join(missing)}, which {verb} not installed.\n"
            f'Install it with:  pip install "pyx2cscope[{gui}]"   (or "pyx2cscope[gui]" for both GUIs)'
        )


def execute_qt(*args, **kwargs):
    """Executes the default Qt GUI interface.

    Args:
        args: non-keyed arguments for Qt App.
        kwargs: keyed arguments for Qt App.

    Raises:
        SystemExit: If the Qt GUI packages are not installed.
    """
    _require("qt")
    import sys

    from PyQt5.QtWidgets import QApplication

    from pyx2cscope.gui.qt.main_window import MainWindow

    # QApplication expects the first argument to be the program name.
    qt_args = sys.argv[:1] + args[0]
    # Initialize a PyQt5 application
    app = QApplication(qt_args)
    # Create an instance of the main window, forwarding CLI kwargs (elf, port, etc.)
    ex = MainWindow(**kwargs)
    # Display the GUI
    ex.show()
    # Start the PyQt5 application event loop
    app.exec_()


def execute_app(**kwargs):
    """Start the new pyX2Cscope app (issue #165): desktop window, or a server for browsers with ``web=True``.

    Args:
        **kwargs: The command-line options (web, dashboard, elf, port, session, host, web_port, root).

    Raises:
        SystemExit: If the packages of the app are not installed.
    """
    from pyx2cscope.app import launcher

    if kwargs.get("web"):
        launcher.run_server(host=kwargs.get("host") or "localhost", port=int(kwargs.get("web_port") or 5000),
                            roots=kwargs.get("root"), elf=kwargs.get("elf"), serial_port=kwargs.get("port"),
                            session=kwargs.get("session"), dashboard=bool(kwargs.get("dashboard")))
    else:
        launcher.run_desktop(elf=kwargs.get("elf"), serial_port=kwargs.get("port"), session=kwargs.get("session"),
                             dashboard=bool(kwargs.get("dashboard")))


def execute_web(*args, **kwargs):
    """Starts the web server.

    Args:
        *args: non-keyed arguments
        **kwargs: keyed arguments related to the web server. See parse_arguments function documentations.

    Raises:
        SystemExit: If the web GUI packages are not installed.
    """
    _require("web")
    from pyx2cscope.gui.web import app

    app.main(*args, **kwargs)
