"""The core library must work without the optional GUI and scripting packages (issue #148).

Each test runs in a subprocess where the optional packages are blocked, so it checks the real
import graph even when the test environment has them installed.
"""

import os
import subprocess
import sys
import textwrap

import pytest

from pyx2cscope.gui import GUI_REQUIREMENTS
from tests import data

OPTIONAL_PACKAGES = ["PyQt5", "pyqtgraph", "numpy", "matplotlib", "flask", "flask_socketio", "pandas",
                     "fastapi", "uvicorn", "webview"]
ELF_FILE = os.path.join(os.path.dirname(data.__file__), "qspin_foc_same54.elf")
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Setting sys.modules[name] = None makes "import name" raise ImportError and find_spec(name) return None
BLOCKER = "import sys\n" + "".join(f"sys.modules[{name!r}] = None\n" for name in OPTIONAL_PACKAGES)


def run_blocked(code: str) -> subprocess.CompletedProcess:
    """Run Python code in a subprocess with the optional packages blocked."""
    return subprocess.run(
        [sys.executable, "-c", BLOCKER + textwrap.dedent(code)],
        capture_output=True, text=True, cwd=REPO_ROOT, timeout=300, check=False,
    )


def test_core_works_without_optional_packages():
    """X2CScope, the parser, the variables, utils and the CLI import and parse an ELF."""
    result = run_blocked(f"""
        import pyx2cscope, pyx2cscope.__main__, pyx2cscope.gui, pyx2cscope.utils
        from pyx2cscope.x2cscope import TriggerConfig, X2CScope
        from pyx2cscope.parser.generic_parser import GenericParser
        from pyx2cscope.variable.variable_factory import VariableFactory
        parser = GenericParser({ELF_FILE!r})
        assert parser.get_var_list(), "no variables parsed"
        print("core ok")
    """)
    assert result.returncode == 0, result.stderr
    assert "core ok" in result.stdout


def test_cli_help_works_without_optional_packages():
    """pyx2cscope --help does not need any GUI package."""
    result = run_blocked("""
        import sys
        from pyx2cscope.__main__ import main
        sys.argv = ["pyx2cscope", "--help"]
        main(["--help"])
    """)
    assert result.returncode == 0, result.stderr
    assert "usage" in result.stdout.lower()


def test_missing_gui_packages_give_install_hint():
    """Starting a GUI without its packages stops with the matching pip install hint."""
    for gui, flag in (("qt", ""), ("web", ', "-w"')):
        result = run_blocked(f"""
            from pyx2cscope.__main__ import main
            main(["-e", {ELF_FILE!r}{flag}])
        """)
        assert result.returncode != 0
        assert f'pip install "pyx2cscope[{gui}]"' in result.stderr
        assert GUI_REQUIREMENTS[gui][0] in result.stderr


def test_missing_app_packages_give_install_hint():
    """Starting the new app without its packages stops with the pip install hint of [app]."""
    for flags in ('"--app"', '"--app", "-w"', '"--dashboard"'):
        result = run_blocked(f"""
            from pyx2cscope.__main__ import main
            main([{flags}])
        """)
        assert result.returncode != 0
        assert 'pip install "pyx2cscope[app]"' in result.stderr


def test_missing_packages_reports_nothing_when_installed():
    """With the dev extra both GUIs are installed and nothing is reported missing."""
    for package in ("PyQt5", "pyqtgraph", "numpy", "flask", "flask_socketio"):
        pytest.importorskip(package)  # skipped in a core-only environment
    from pyx2cscope.gui import missing_packages

    assert missing_packages("qt") == []
    assert missing_packages("web") == []
