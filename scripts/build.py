"""Build the standalone Windows executable of pyX2Cscope and the zip attached to a GitHub release.

Used locally and by the release workflow (``.github/workflows/buildexe.yml``), so both build the same way:

1. PyInstaller builds ``dist/pyX2Cscope`` with ``pyx2cscope_win.spec``; ``pyX2Cscope.exe.config`` is
   copied next to the executable (.NET loads the files of a downloaded zip, see scripts/pyX2Cscope.exe.config).
2. Smoke test, with every file marked as downloaded from the internet like after unzipping a download:
   the executable prints its version; ``-w --demo`` serves the app connected to the simulated target
   (``/api/status``), accepts the live connection (WebSocket ``/ws``), and the window backend (.NET,
   pythonnet) loads, checked by a script run in the app.
3. ``dist/pyX2Cscope_win_amd64_<tag>.zip`` is created; the update check of the app looks for this name.

Usage::

    python scripts/build.py                 # tag v<version of pyproject.toml>
    python scripts/build.py --tag v0.7.5    # the release tag; must match the version
    python scripts/build.py --no-test       # skip the smoke test

Linux and the Raspberry Pi use pip (see doc/install.rst); there is no executable for them.
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "pyx2cscope_win.spec"
DIST = ROOT / "dist"
PROGRAM_DIR = DIST / "pyX2Cscope"
EXECUTABLE = PROGRAM_DIR / "pyX2Cscope.exe"
RUNTIME_CONFIG = ROOT / "scripts" / "pyX2Cscope.exe.config"
ZIP_PREFIX = "pyX2Cscope_win_amd64_"     # pyx2cscope/app/updates.py looks for this name
DOWNLOADED_MARK = "[ZoneTransfer]\r\nZoneId=3\r\n"   # what Windows writes to the files of a downloaded zip
HTTP_SWITCHING_PROTOCOLS = b" 101 "
SCRIPT_TIMEOUT_S = 60
COMMAND_TIMEOUT_S = 60
SERVER_TIMEOUT_S = 60
POLL_S = 0.5
HTTP_TIMEOUT_S = 2


def fail(message: str):
    """Stop the build with an error message."""
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def project_version() -> str:
    """Return the version in the [project] table of pyproject.toml."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^\[project\][^\[]*?^version\s*=\s*"([^"]+)"', text, re.MULTILINE | re.DOTALL)
    if not match:
        fail("no version in the [project] table of pyproject.toml")
    return match.group(1)


def check_tag(tag: str, version: str):
    """Stop if the release tag does not name the version that is built (``v0.7.5`` or ``0.7.5``)."""
    if tag.removeprefix("v") != version:
        fail(f"tag {tag} does not match the version {version} in pyproject.toml")


def build_executable():
    """Run PyInstaller with the Windows spec (its output is shown as it runs)."""
    print(f"Building {EXECUTABLE.relative_to(ROOT)} with PyInstaller...", flush=True)
    result = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC)],
                            cwd=ROOT, check=False)
    if result.returncode != 0:
        fail(f"PyInstaller exit code {result.returncode}")
    if not EXECUTABLE.is_file():
        fail(f"{EXECUTABLE} was not built")
    (PROGRAM_DIR / RUNTIME_CONFIG.name).write_bytes(RUNTIME_CONFIG.read_bytes())
    print(f"Copied {RUNTIME_CONFIG.name}")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def smoke_test(version: str):
    """Start the built executable as a downloaded copy: version, demo app, live connection, window backend.

    Raises:
        SystemExit: If the executable does not start, prints another version or a check fails.
    """
    marked = mark_as_downloaded()
    try:
        print(f"Smoke test (as downloaded: {marked} files marked): --version", flush=True)
        result = subprocess.run([str(EXECUTABLE), "--version"], capture_output=True, text=True,
                                timeout=COMMAND_TIMEOUT_S, check=False)
        if result.returncode != 0 or not result.stdout.strip().endswith(version):
            fail(f"pyX2Cscope.exe --version: exit code {result.returncode}, output {result.stdout.strip()!r} "
                 f"{result.stderr.strip()!r}")
        port = _free_port()
        print(f"Smoke test: -w --demo on port {port}", flush=True)
        process = subprocess.Popen([str(EXECUTABLE), "-w", "--demo", "-wp", str(port)], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True)
        problems = []
        try:
            status = _wait_for_status(process, port)
            if status is not None:
                problems += [p for p in (_check_websocket(port), _check_window_backend(port)) if p]
        finally:
            process.kill()
            output = process.communicate(timeout=COMMAND_TIMEOUT_S)[0]
    finally:
        unmark()
    if status is None:
        fail(f"the app did not answer on port {port}. Output:\n{output}")
    if not status.get("connected"):
        fail(f"the app answered but did not connect to the demo target: {status}. Output:\n{output}")
    if problems:
        fail("\n".join(problems) + f"\nOutput:\n{output}")
    print(f"Smoke test passed: {status.get('device_info', {}).get('processor_id')}, "
          f"{status.get('variables')} variables, live connection and window backend work")


def mark_as_downloaded() -> int:
    """Mark every file of the program like Windows does when a downloaded zip is unpacked; return the count."""
    count = 0
    for path in PROGRAM_DIR.rglob("*"):
        if path.is_file():
            with open(f"{path}:Zone.Identifier", "w", encoding="ascii", newline="") as f:
                f.write(DOWNLOADED_MARK)
            count += 1
    return count


def unmark():
    """Remove the marks of :func:`mark_as_downloaded`."""
    for path in PROGRAM_DIR.rglob("*"):
        if path.is_file():
            try:
                os.remove(f"{path}:Zone.Identifier")
            except OSError:
                pass


def _check_websocket(port: int):
    """Open the live connection (/ws) like the browser does; return a problem or None."""
    request = (f"GET /ws HTTP/1.1\r\nHost: localhost:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=HTTP_TIMEOUT_S) as s:
            s.sendall(request.encode("ascii"))
            answer = s.recv(1024)
    except OSError as exc:
        return f"live connection (WebSocket /ws): {exc}"
    first = answer.split(b"\r\n", 1)[0]
    if HTTP_SWITCHING_PROTOCOLS not in first:
        return f"live connection (WebSocket /ws) refused: {first.decode('latin-1')!r} (is a WebSocket library missing?)"
    print("Smoke test: live connection (WebSocket) accepted")
    return None


def _check_window_backend(port: int):
    """Let the app run a script that loads the window backend (.NET, pythonnet); return a problem or None."""
    folder = Path(tempfile.mkdtemp(prefix="pyx2cscope-smoke-"))
    script, result = folder / "window_backend.py", folder / "result.txt"
    script.write_text(textwrap.dedent(f"""
        from pyx2cscope.app.launcher import window_backend_problem
        with open(r"{result}", "w", encoding="utf-8") as f:
            f.write(window_backend_problem() or "ok")
    """), encoding="utf-8")
    body = json.dumps({"path": str(script)}).encode()
    request = urllib.request.Request(f"http://localhost:{port}/api/script/run", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S).close()  # noqa: S310 - local
    except (urllib.error.URLError, OSError) as exc:
        return f"window backend: could not run the check script: {exc}"
    deadline = time.monotonic() + SCRIPT_TIMEOUT_S
    while time.monotonic() < deadline and not result.is_file():
        time.sleep(POLL_S)
    time.sleep(POLL_S)
    answer = result.read_text(encoding="utf-8").strip() if result.is_file() else "no answer from the check script"
    if answer != "ok":
        return f"window backend: {answer}"
    print("Smoke test: window backend (.NET) loads from a downloaded copy")
    return None


def _wait_for_status(process: subprocess.Popen, port: int):
    """Poll /api/status until the app answers with a connection; None on a timeout or exit."""
    deadline = time.monotonic() + SERVER_TIMEOUT_S
    url = f"http://localhost:{port}/api/status"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return None
        try:
            with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_S) as response:  # noqa: S310 - local
                status = json.load(response)
            if status.get("connected"):
                return status
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(POLL_S)
    return None


def create_zip(tag: str) -> Path:
    """Zip dist/pyX2Cscope (with the folder pyX2Cscope inside the zip) and return the zip."""
    archive = DIST / f"{ZIP_PREFIX}{tag}.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(PROGRAM_DIR.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(DIST))
    print(f"Created {archive.relative_to(ROOT)} ({archive.stat().st_size / 1e6:.1f} MB)")
    return archive


def main(argv=None):
    """Build, test and zip the Windows executable."""
    parser = argparse.ArgumentParser(description="Build the standalone Windows executable of pyX2Cscope.")
    parser.add_argument("--tag", help="release tag used in the zip name (default: v<version>)")
    parser.add_argument("--no-test", action="store_true", help="skip the smoke test of the executable")
    args = parser.parse_args(argv)
    if os.name != "nt":
        fail("the executable is built on Windows; Linux and the Raspberry Pi use pip (doc/install.rst)")
    version = project_version()
    tag = args.tag or f"v{version}"
    check_tag(tag, version)
    print(f"pyX2Cscope {version} ({tag})")
    build_executable()
    if not args.no_test:
        smoke_test(version)
    archive = create_zip(tag)
    print(f"\nDone: {archive}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"zip={archive}\n")


if __name__ == "__main__":
    main()
