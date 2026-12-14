"""The pyX2Cscope application: one GUI for the desktop (pywebview window) and for remote use (browser).

The backend (:mod:`pyx2cscope.app.server`, FastAPI) owns the connection to the target, the files and the
sessions; the frontend (Svelte, built into ``pyx2cscope/app/static``) only displays them. The same backend
serves the main application and the dashboard (``pyx2cscope --dashboard``).

Install it with ``pip install "pyx2cscope[app]"``. The core modules of pyX2Cscope never import this package.
"""

import importlib.util

# Import names of the packages the application needs (installed by the extra [app])
APP_REQUIREMENTS = ("fastapi", "uvicorn", "websockets", "numpy")   # websockets: the live connection
# Only needed for the desktop window (pywebview); the browser mode runs without it
DESKTOP_REQUIREMENTS = ("webview",)


def missing_packages(desktop: bool = False) -> list:
    """Return the packages of the application that are not installed.

    Args:
        desktop: Also check the packages of the desktop window.

    Returns:
        list: The import names of the missing packages, empty if the application can run.
    """
    names = APP_REQUIREMENTS + (DESKTOP_REQUIREMENTS if desktop else ())
    return [name for name in names if importlib.util.find_spec(name) is None]
