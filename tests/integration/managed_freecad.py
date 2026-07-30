"""Reusable lifecycle management for standalone FreeCAD + MCP bridge processes.

Consolidates the binary discovery, bridge-auth, and process cleanup logic that
used to be duplicated (with varying degrees of correctness) across
``test_e2e_release_flow.py``, ``test_e2e_gui_screenshot.py``, and
``test_shutdown_crash.py``. In particular this fixes two bugs found in the
older ``test_shutdown_crash.py`` helpers: they used unauthenticated
``xmlrpc.client.ServerProxy`` calls (rejected once the bridge started
requiring a token) and never looked for the AppImage-extracted binary at
``~/freecad-appimage/squashfs-root``.
"""

from __future__ import annotations

import os
import platform
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from freecad_mcp.bridge.xmlrpc import AuthenticatedXmlRpcProxy

_APPIMAGE_BIN_DIR = Path.home() / "freecad-appimage" / "squashfs-root" / "usr" / "bin"


def find_freecad_binary(*, gui: bool) -> str | None:
    """Locate the FreeCAD executable.

    Args:
        gui: True to find the GUI binary (``freecad``), False for the
            headless command (``freecadcmd``).

    Returns:
        Path to the binary, or None if not found. Checks (in order) an
        explicit ``FREECAD_GUI_CMD``/``FREECAD_CMD`` env override, PATH, the
        AppImage extracted at ``~/freecad-appimage/squashfs-root``, and a few
        common install locations per platform.
    """
    env_var = "FREECAD_GUI_CMD" if gui else "FREECAD_CMD"
    env_cmd = os.environ.get(env_var)
    if env_cmd:
        return env_cmd

    name = "freecad" if gui else "freecadcmd"
    candidates = [
        shutil.which(name),
        shutil.which(name.capitalize()),
        str(_APPIMAGE_BIN_DIR / name),
    ]
    system = platform.system()
    if system == "Linux":
        candidates += [
            f"/usr/bin/{name}",
            f"/usr/local/bin/{name}",
            f"/opt/freecad/bin/{name.capitalize()}",
        ]
    elif system == "Darwin":
        candidates += [
            f"/Applications/FreeCAD.app/Contents/Resources/bin/{name}",
            os.path.expanduser(
                f"~/Applications/FreeCAD.app/Contents/Resources/bin/{name}"
            ),
        ]
    elif system == "Windows":
        program_files = os.environ.get("PROGRAMFILES", "")
        candidates += [
            os.path.join(program_files, f"FreeCAD 1.1/bin/{name.capitalize()}.exe"),
            os.path.join(program_files, f"FreeCAD/bin/{name.capitalize()}.exe"),
        ]

    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def is_port_open(port: int, host: str = "localhost") -> bool:
    """Return True if ``host:port`` accepts a TCP connection."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(1)
            return sock.connect_ex((host, port)) == 0
    except OSError:
        return False


class ManagedFreeCADProcess:
    """Launches and reliably tears down a standalone FreeCAD + MCP bridge process.

    Starts FreeCAD in its own process group on POSIX platforms so cleanup can
    signal the whole group, not just the launcher PID -- FreeCAD/Qt can leave
    behind helper processes that survive a plain ``terminate()`` on the
    parent alone, which is the "zombie/re-spawn" symptom documented in
    ``docs/HARDENING_SPIKE.md``.
    """

    def __init__(
        self,
        binary: str,
        script_path: str | Path,
        *,
        token: str,
        xmlrpc_port: int = 9875,
        socket_port: int = 9876,
        token_file: Path | None = None,
        extra_env: dict[str, str] | None = None,
        cwd: str | Path | None = None,
    ) -> None:
        self.binary = binary
        self.script_path = str(script_path)
        self.token = token
        self.xmlrpc_port = xmlrpc_port
        self.socket_port = socket_port
        self.token_file = token_file
        self.cwd = str(cwd) if cwd else None
        self._extra_env = extra_env or {}
        self.process: subprocess.Popen[bytes] | None = None
        self._use_process_group = platform.system() != "Windows"

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["FREECAD_BRIDGE_TOKEN"] = self.token
        env["FREECAD_MCP_TESTING"] = "1"
        env["FREECAD_XMLRPC_PORT"] = str(self.xmlrpc_port)
        env["FREECAD_SOCKET_PORT"] = str(self.socket_port)
        if self.token_file is not None:
            env["FREECAD_BRIDGE_TOKEN_FILE"] = str(self.token_file)
        env.update(self._extra_env)
        return env

    def start(self) -> None:
        """Launch the FreeCAD process in its own process group."""
        if self.process is not None:
            raise RuntimeError("Process already started")
        popen_kwargs: dict[str, Any] = {}
        if self._use_process_group:
            popen_kwargs["start_new_session"] = True
        self.process = subprocess.Popen(  # noqa: S603
            [self.binary, self.script_path],
            cwd=self.cwd,
            env=self._build_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **popen_kwargs,
        )

    def wait_for_bridge(self, timeout: float = 60.0) -> AuthenticatedXmlRpcProxy:
        """Poll the XML-RPC endpoint until ``ping`` succeeds.

        Returns:
            An authenticated proxy ready to use.

        Raises:
            RuntimeError: If FreeCAD exits before the bridge comes up, or the
                timeout elapses first.
        """
        proxy = AuthenticatedXmlRpcProxy(
            f"http://localhost:{self.xmlrpc_port}", token=self.token
        )
        deadline = time.monotonic() + timeout
        last_error = ""
        while time.monotonic() < deadline:
            if self.process is not None and self.process.poll() is not None:
                raise RuntimeError(
                    "FreeCAD exited before the bridge became ready "
                    f"(exit code {self.process.returncode})"
                )
            try:
                result = proxy.ping()
                if isinstance(result, dict) and result.get("pong"):
                    return proxy
            except Exception as e:
                last_error = str(e)
            time.sleep(0.5)
        raise RuntimeError(
            f"Bridge did not become ready within {timeout}s: {last_error}"
        )

    def is_gui_available(self, proxy: AuthenticatedXmlRpcProxy) -> bool:
        """Return True if ``FreeCAD.GuiUp`` is true in the running instance."""
        try:
            result = proxy.execute(
                "import FreeCAD\n_result_ = {'gui_up': bool(FreeCAD.GuiUp)}"
            )
            if isinstance(result, dict) and result.get("success"):
                inner = result.get("result")
                if isinstance(inner, dict):
                    return bool(inner.get("gui_up"))
        except Exception:
            pass
        return False

    def send_quit(self, proxy: AuthenticatedXmlRpcProxy) -> bool:
        """Ask FreeCAD to close its main window for a clean Qt shutdown."""
        try:
            proxy.execute(
                """
import FreeCAD
if FreeCAD.GuiUp:
    import FreeCADGui
    mainWindow = FreeCADGui.getMainWindow()
    if mainWindow:
        mainWindow.close()
"""
            )
            return True
        except Exception:
            return False

    def poll(self) -> int | None:
        """Return the exit code if the process has exited, else None."""
        if self.process is None:
            return None
        return self.process.poll()

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the process to exit and return its exit code."""
        if self.process is None:
            raise RuntimeError("Process was never started")
        return self.process.wait(timeout=timeout)

    def send_signal(self, sig: int) -> None:
        """Signal the process (or its whole process group, on POSIX)."""
        if self.process is None:
            return
        if self._use_process_group:
            try:
                os.killpg(os.getpgid(self.process.pid), sig)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            self.process.send_signal(sig)
        except ProcessLookupError:
            pass

    def stop(self, timeout: float = 10.0) -> int | None:
        """Best-effort teardown: escalate SIGTERM -> SIGKILL, verify port release.

        Idempotent: safe to call after the process already exited on its own
        (e.g. following a graceful ``send_quit``).

        Returns:
            The process exit code, or None if the process was never started.
        """
        if self.process is None:
            return None
        if self.process.poll() is None:
            self.send_signal(signal.SIGTERM)
            try:
                self.process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.send_signal(signal.SIGKILL)
                try:
                    self.process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    pass

        # Best-effort: confirm the bridge port was actually released. A
        # lingering listener here is the zombie/re-spawn symptom documented
        # in docs/HARDENING_SPIKE.md.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and is_port_open(self.xmlrpc_port):
            time.sleep(0.2)

        if self.token_file is not None and self.token_file.exists():
            self.token_file.unlink()

        return self.process.returncode

    def communicate_output(self, timeout: float = 5.0) -> tuple[str, str]:
        """Return decoded (stdout, stderr), best-effort."""
        if self.process is None:
            return "", ""
        try:
            stdout_b, stderr_b = self.process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            return "", ""
        stdout = stdout_b.decode("utf-8", errors="replace") if stdout_b else ""
        stderr = stderr_b.decode("utf-8", errors="replace") if stderr_b else ""
        return stdout, stderr

    def __enter__(self) -> ManagedFreeCADProcess:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()
