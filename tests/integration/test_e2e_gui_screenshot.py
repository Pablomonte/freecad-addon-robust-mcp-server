"""End-to-end GUI screenshot test against FreeCAD 1.1.3.

This test starts a fresh FreeCAD GUI process (using the AppImage extracted
in ``~/freecad-appimage/squashfs-root`` or a ``FREECAD_GUI_CMD`` override),
waits for the MCP bridge to come up, and verifies that a real 3D render can
be captured through the MCP bridge.

The test is marked ``standalone_freecad`` so the integration conftest does not
require a pre-existing bridge connection. It is skipped automatically when no
real X display is available (e.g. plain SSH sessions without X forwarding or
xvfb).
"""

from __future__ import annotations

import base64
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from freecad_mcp.bridge.base import ViewAngle
from freecad_mcp.bridge.screenshot import validate_screenshot_image
from freecad_mcp.bridge.xmlrpc import AuthenticatedXmlRpcProxy, XmlRpcBridge

XMLRPC_PORT = 9885
SOCKET_PORT = 9886
FREECAD_GUI_CMD_ENV = "FREECAD_GUI_CMD"
TEST_TOKEN = "e2e-gui-screenshot-token"  # noqa: S105


def _is_display_available() -> bool:
    """Return True if a real X display is reachable on ``$DISPLAY``."""
    display = os.environ.get("DISPLAY")
    if not display:
        return False
    xset = shutil.which("xset")
    if not xset:
        return False
    try:
        subprocess.run(  # noqa: S603
            [xset, "-q"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=5,
        )
        return True
    except Exception:
        return False


def _find_freecad_gui() -> str | None:
    """Return the FreeCAD GUI command to use."""
    env_cmd = os.environ.get(FREECAD_GUI_CMD_ENV)
    if env_cmd:
        return env_cmd
    candidates = [
        shutil.which("freecad"),
        shutil.which("FreeCAD"),
        str(
            Path.home()
            / "freecad-appimage"
            / "squashfs-root"
            / "usr"
            / "bin"
            / "freecad"
        ),
        "/usr/bin/freecad",
        "/usr/local/bin/freecad",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _is_port_open(port: int) -> bool:
    """Return True if localhost:port accepts a TCP connection."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(1)
            return sock.connect_ex(("localhost", port)) == 0
    except OSError:
        return False


def _wait_for_bridge(port: int, timeout: float = 60.0) -> AuthenticatedXmlRpcProxy:
    """Poll the bridge XML-RPC endpoint until it responds to ping."""
    proxy = AuthenticatedXmlRpcProxy(f"http://localhost:{port}", token=TEST_TOKEN)
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            result = proxy.ping()
            if result.get("pong"):
                return proxy
        except Exception as e:
            last_error = str(e)
        time.sleep(0.5)
    raise RuntimeError(f"Bridge did not become ready within {timeout}s: {last_error}")


@pytest.fixture(scope="module")
def freecad_gui_bridge() -> Any:
    """Start FreeCAD GUI with the bridge and yield an authenticated proxy."""
    if not _is_display_available():
        pytest.skip(
            "No X display available; set DISPLAY or run under xvfb-run "
            "(e.g. `xvfb-run -a pytest tests/integration/test_e2e_gui_screenshot.py`)"
        )

    freecad_cmd = _find_freecad_gui()
    if not freecad_cmd:
        pytest.skip("FreeCAD GUI command not found; set FREECAD_GUI_CMD")

    if _is_port_open(XMLRPC_PORT) or _is_port_open(SOCKET_PORT):
        pytest.skip(
            f"Bridge ports {XMLRPC_PORT}/{SOCKET_PORT} are already in use; "
            "cannot run standalone GUI E2E test"
        )

    project_root = Path(__file__).resolve().parents[2]
    script_path = (
        project_root
        / "freecad"
        / "RobustMCPBridge"
        / "freecad_mcp_bridge"
        / "startup_bridge.py"
    )
    assert script_path.exists(), f"Bridge script not found: {script_path}"

    token_file = Path.home() / ".config" / "freecad-mcp" / "e2e-gui-screenshot-token"
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(TEST_TOKEN)

    env = os.environ.copy()
    env["FREECAD_BRIDGE_TOKEN"] = TEST_TOKEN
    env["FREECAD_BRIDGE_TOKEN_FILE"] = str(token_file)
    env["FREECAD_MCP_TESTING"] = "1"
    env["FREECAD_XMLRPC_PORT"] = str(XMLRPC_PORT)
    env["FREECAD_SOCKET_PORT"] = str(SOCKET_PORT)

    assert freecad_cmd is not None  # skipped above otherwise
    process = subprocess.Popen(  # noqa: S603
        [freecad_cmd, str(script_path)],
        cwd=str(project_root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    proxy = None
    try:
        proxy = _wait_for_bridge(XMLRPC_PORT, timeout=60.0)
        yield proxy
    finally:
        if proxy is None:
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
            print("FreeCAD GUI stdout:", stdout)
            print("FreeCAD GUI stderr:", stderr)
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if token_file.exists():
            token_file.unlink()


@pytest.mark.standalone_freecad
@pytest.mark.integration
class TestE2EGuiScreenshot:
    """Verify that screenshots captured from a real FreeCAD GUI contain geometry."""

    def test_screenshot_via_mcp_bridge(
        self, freecad_gui_bridge: AuthenticatedXmlRpcProxy
    ) -> None:
        """Create a box and capture a screenshot through the MCP bridge."""
        # Create a visible document and box. Use a unique name to avoid collisions.
        response = freecad_gui_bridge.execute(
            """
import FreeCAD as App
import FreeCADGui

doc_name = "GuiScreenshotDoc"
if doc_name in App.listDocuments():
    App.closeDocument(doc_name)

doc = App.newDocument(doc_name)
box = doc.addObject("Part::Box", "Box")
box.Length = 40
box.Width = 20
box.Height = 10
doc.recompute()

App.setActiveDocument(doc.Name)
if App.GuiUp:
    FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
    FreeCADGui.updateGui()

_result_ = {"doc_name": doc.Name, "box_name": box.Name}
"""
        )
        assert isinstance(response, dict)
        assert response.get("success") is True, response

        # Use the async bridge to call the MCP-style get_screenshot method.
        async def _capture() -> dict[str, Any]:
            bridge = XmlRpcBridge(
                host="localhost",
                port=XMLRPC_PORT,
                token=TEST_TOKEN,
                timeout=30.0,
            )
            await bridge.connect()
            try:
                result = await bridge.get_screenshot(
                    width=640,
                    height=480,
                    view_angle=ViewAngle.ISOMETRIC,
                )
                return {
                    "success": result.success,
                    "error": result.error,
                    "data": result.data,
                    "format": result.format,
                }
            finally:
                await bridge.disconnect()

        import asyncio

        screenshot = asyncio.run(_capture())
        assert screenshot["success"] is True, screenshot.get("error")
        assert screenshot["format"] == "png"
        assert screenshot["data"], "Screenshot returned no image data"

        image_bytes = base64.b64decode(screenshot["data"])
        # The bridge now retries once and validates that the image contains
        # geometry (not only background pixels). Pillow verifies dimensions and
        # non-background pixel ratio.
        validate_screenshot_image(image_bytes, expected_width=640, expected_height=480)

    def test_screenshot_white_background_via_mcp_bridge(
        self, freecad_gui_bridge: AuthenticatedXmlRpcProxy
    ) -> None:
        """Capture a screenshot with an explicit neutral background."""

        async def _capture() -> dict[str, Any]:
            bridge = XmlRpcBridge(
                host="localhost",
                port=XMLRPC_PORT,
                token=TEST_TOKEN,
                timeout=30.0,
            )
            await bridge.connect()
            try:
                result = await bridge.get_screenshot(
                    width=640,
                    height=480,
                    view_angle=ViewAngle.ISOMETRIC,
                    background="White",
                )
                return {
                    "success": result.success,
                    "error": result.error,
                    "data": result.data,
                    "format": result.format,
                }
            finally:
                await bridge.disconnect()

        import asyncio

        screenshot = asyncio.run(_capture())
        assert screenshot["success"] is True, screenshot.get("error")
        image_bytes = base64.b64decode(screenshot["data"])
        validate_screenshot_image(image_bytes, expected_width=640, expected_height=480)

    def test_raw_xmlrpc_get_view_renders_geometry(
        self, freecad_gui_bridge: AuthenticatedXmlRpcProxy
    ) -> None:
        """`get_view` now frames geometry, so it should return a non-empty image."""
        # Ensure the document exists with a box.
        freecad_gui_bridge.execute(
            """
import FreeCAD as App
doc_name = "GuiScreenshotDoc"
doc = App.getDocument(doc_name) if doc_name in App.listDocuments() else App.newDocument(doc_name)
if "Box" not in [o.Name for o in doc.Objects]:
    box = doc.addObject("Part::Box", "Box")
    box.Length = 40
    box.Width = 20
    box.Height = 10
    doc.recompute()
_result_ = True
"""
        )

        response = freecad_gui_bridge.get_view(640, 480, "Isometric")
        assert isinstance(response, dict)
        assert response.get("success") is True
        image_bytes = base64.b64decode(response["data"])
        validate_screenshot_image(image_bytes, expected_width=640, expected_height=480)
