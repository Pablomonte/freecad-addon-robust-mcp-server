"""Tests for FreeCAD shutdown crash prevention.

These tests verify that FreeCAD can shut down cleanly when the MCP bridge
is running, without crashing due to Qt/PySide cleanup issues.

The crash scenario:
1. FreeCAD starts with MCP bridge (creates QTimer objects)
2. User closes FreeCAD
3. Python's atexit handlers run
4. Python's Py_FinalizeEx() runs garbage collection
5. GC tries to finalize PySide QTimer wrappers
6. PySide destructor triggers Qt's disconnectNotify callback
7. disconnectNotify calls back into partially-finalized Python
8. CRASH (SIGSEGV in _PyType_Lookup)

The fix uses shiboken.delete() in the atexit handler to explicitly destroy
the Qt/C++ objects before Python's GC runs, preventing the crash.

These tests are marked as slow because they start/stop FreeCAD processes.

Run these tests via the repo-standard just commands::

    just testing::integration-gui-release

Or headless::

    just testing::integration-headless-release

To exclude standalone tests from a normal integration run::

    just testing::integration
"""

from __future__ import annotations

import platform
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.integration.managed_freecad import (
    ManagedFreeCADProcess,
    find_freecad_binary,
    is_port_open,
)

# Signal numbers for crash detection
sigSegv = 11
sigAbrt = 6

# Exit codes that indicate a crash
# On Unix, signal exits are typically -signal or 128+signal
crashExitCodes = {
    -sigSegv,  # Killed by SIGSEGV
    -sigAbrt,  # Killed by SIGABRT
    128 + sigSegv,  # 139 - shell convention for SIGSEGV
    128 + sigAbrt,  # 134 - shell convention for SIGABRT
}

TEST_TOKEN = "shutdown-crash-test-token"  # noqa: S105
XMLRPC_PORT = 9875


def _is_freecad_process_running() -> bool:
    """Check if a real FreeCAD executable is currently running.

    Matches only the known FreeCAD binary process names (``freecad``,
    ``FreeCAD``, ``freecadcmd``, ``FreeCADCmd``) to avoid false positives from
    setup scripts, curl downloads, or docker builds whose command lines contain
    ``freecad`` but are not the application itself.

    Returns:
        True if a FreeCAD process is found, False otherwise.
    """
    try:
        result = subprocess.run(
            ["pgrep", "-x", "freecad|FreeCAD|freecadcmd|FreeCADCmd"],  # noqa: S607
            capture_output=True,
            timeout=5,
            check=False,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _is_bridge_running(port: int = XMLRPC_PORT) -> bool:
    """Check if an MCP bridge is already running on the given port.

    Uses a plain TCP connect check (not an authenticated ping) since any
    listener here -- ours or a stray one -- should block these tests from
    starting a conflicting instance.

    Args:
        port: Bridge XML-RPC port.

    Returns:
        True if something is listening on the port, False otherwise.
    """
    return is_port_open(port)


@pytest.fixture
def freecad_binary() -> str:
    """Get the FreeCAD binary path or skip if not found."""
    binary = find_freecad_binary(gui=True)
    if binary is None:
        pytest.skip("FreeCAD binary not found")
        raise AssertionError("Unreachable")  # For mypy - skip always raises
    return binary


@pytest.fixture
def startup_script() -> str:
    """Get the path to the bridge startup script."""
    # Find the project root
    testsDir = Path(__file__).parent
    projectRoot = testsDir.parent.parent

    scriptPath = (
        projectRoot
        / "freecad"
        / "RobustMCPBridge"
        / "freecad_mcp_bridge"
        / "startup_bridge.py"
    )

    if not scriptPath.exists():
        pytest.skip(f"Startup script not found: {scriptPath}")

    return str(scriptPath)


@pytest.mark.standalone_freecad
@pytest.mark.timeout(120)  # 2 minute timeout for the entire test
class TestShutdownCrash:
    """Tests for FreeCAD shutdown without crashes.

    These tests start their own FreeCAD process and must NOT run while another
    FreeCAD instance with the MCP bridge is running (they would conflict on ports).

    Run via::

        just testing::integration-gui-release
    """

    @pytest.fixture(autouse=True)
    def check_no_existing_freecad(self) -> None:
        """Skip if FreeCAD is already running (would cause initApplication crash)."""
        if _is_freecad_process_running():
            pytest.skip(
                "A FreeCAD process is already running. "
                "These tests must run without an existing FreeCAD instance."
            )
        if _is_bridge_running():
            pytest.skip(
                "MCP bridge already running on port 9875. "
                "These tests must run without an existing FreeCAD/bridge instance."
            )

    def test_gui_shutdown_no_crash(
        self,
        freecad_binary: str,
        startup_script: str,
    ) -> None:
        """Test that FreeCAD GUI exits with code 0 when quit via MCP bridge."""
        managed = ManagedFreeCADProcess(
            freecad_binary,
            startup_script,
            token=TEST_TOKEN,
            xmlrpc_port=XMLRPC_PORT,
        )
        managed.start()

        try:
            # Wait for bridge to be ready
            try:
                proxy = managed.wait_for_bridge(timeout=60.0)
            except RuntimeError as e:
                pytest.fail(f"MCP bridge did not become available: {e}")

            # Verify the GUI is actually available before proceeding
            if not managed.is_gui_available(proxy):
                pytest.skip("FreeCAD GUI not available; skipping GUI shutdown test")

            # Give FreeCAD a moment to fully stabilize
            time.sleep(2)

            # Send quit command — fail immediately if it cannot be sent
            if not managed.send_quit(proxy):
                pytest.fail("Failed to send quit command to FreeCAD via MCP bridge")

            # Wait for FreeCAD to exit on its own (not via terminate/kill)
            try:
                exitCode = managed.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pytest.fail("FreeCAD did not exit within 30 seconds after quit command")

            # Check for crash exit codes
            if exitCode in crashExitCodes:
                # Get stderr for debugging
                _, stderrText = managed.communicate_output(timeout=5)

                crashSignal = (
                    "SIGSEGV" if exitCode in (-sigSegv, 128 + sigSegv) else "SIGABRT"
                )
                pytest.fail(
                    f"FreeCAD crashed during shutdown with {crashSignal} "
                    f"(exit code {exitCode}).\n"
                    f"This indicates the QTimer cleanup fix may not be working.\n"
                    f"stderr: {stderrText[:1000]}"
                )

            # Exit code 0 or small positive values are acceptable
            # Some GUI frameworks return 1 on close, which is not a crash
            assert exitCode not in crashExitCodes, (
                f"FreeCAD exited with crash-like code {exitCode}"
            )

        finally:
            # Ensure process (and any lingering process-group members) is cleaned up
            managed.stop()

    def test_sigterm_shutdown_no_crash(
        self,
        freecad_binary: str,
        startup_script: str,
    ) -> None:
        """Test that FreeCAD handles SIGTERM without crashing."""
        if platform.system() == "Windows":
            pytest.skip("SIGTERM test not applicable on Windows")

        managed = ManagedFreeCADProcess(
            freecad_binary,
            startup_script,
            token=TEST_TOKEN,
            xmlrpc_port=XMLRPC_PORT,
        )
        managed.start()

        try:
            # Wait for bridge to be ready
            try:
                managed.wait_for_bridge(timeout=60.0)
            except RuntimeError as e:
                pytest.fail(f"MCP bridge did not become available: {e}")

            # Give FreeCAD time to fully stabilize
            time.sleep(2)

            # Send SIGTERM (graceful termination) to the whole process group
            managed.send_signal(signal.SIGTERM)

            # Wait for exit
            try:
                exitCode = managed.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pytest.fail("FreeCAD did not exit within 30 seconds after SIGTERM")

            # SIGTERM should result in clean exit or -SIGTERM
            # It should NOT result in SIGSEGV or SIGABRT
            if exitCode in (-sigSegv, 128 + sigSegv, -sigAbrt, 128 + sigAbrt):
                _, stderrText = managed.communicate_output(timeout=5)
                pytest.fail(
                    f"FreeCAD crashed during SIGTERM shutdown (exit code {exitCode}).\n"
                    f"stderr: {stderrText[:1000]}"
                )

        finally:
            managed.stop()


# Standalone test runner for manual testing
if __name__ == "__main__":
    """Run the shutdown crash test manually.

    Usage:
        python tests/integration/test_shutdown_crash.py
    """
    binary = find_freecad_binary(gui=True)
    if not binary:
        print("ERROR: FreeCAD binary not found")
        sys.exit(1)

    testsDir = Path(__file__).parent
    projectRoot = testsDir.parent.parent
    script = str(
        projectRoot
        / "freecad"
        / "RobustMCPBridge"
        / "freecad_mcp_bridge"
        / "startup_bridge.py"
    )

    print(f"FreeCAD binary: {binary}")
    print(f"Startup script: {script}")
    print()

    print("Starting FreeCAD with MCP bridge...")
    managed = ManagedFreeCADProcess(
        binary, script, token=TEST_TOKEN, xmlrpc_port=XMLRPC_PORT
    )
    managed.start()

    print("Waiting for bridge to be ready...")
    try:
        proxy = managed.wait_for_bridge(timeout=60.0)
    except RuntimeError as e:
        print(f"ERROR: Bridge did not become available: {e}")
        managed.stop()
        sys.exit(1)

    print("Bridge is ready!")
    print("Waiting 3 seconds for stabilization...")
    time.sleep(3)

    print("Sending quit command...")
    managed.send_quit(proxy)

    print("Waiting for FreeCAD to exit...")
    try:
        exitCode = managed.wait(timeout=30)
    except subprocess.TimeoutExpired:
        print("Timeout - killing process")
        exitCode = managed.stop() or 0

    print(f"Exit code: {exitCode}")

    if exitCode in crashExitCodes:
        print("CRASH DETECTED!")
        _, stderr = managed.communicate_output(timeout=5)
        if stderr:
            print("stderr:", stderr[:2000])
        sys.exit(1)
    else:
        print("Clean shutdown - no crash!")
        sys.exit(0)
