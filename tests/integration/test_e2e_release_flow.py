"""End-to-end release flow against FreeCAD 1.1.3.

This test starts a fresh FreeCAD headless process (using the AppImage extracted
in ``~/freecad-appimage/squashfs-root`` or a ``FREECAD_CMD`` override), waits for
the MCP bridge to come up, and runs a complete parametric workflow:

1. New document
2. Sketcher profile + PartDesign pad
3. Boolean pocket (cut a hole)
4. Boolean fuse (add a cylinder)
5. Screenshot attempt (expected to fail in headless mode, documented)
6. Export STEP and STL
7. Save FCStd, close, reopen, and validate geometry

The test is marked ``standalone_freecad`` so the integration conftest does not
require a pre-existing bridge.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from freecad_mcp.bridge.xmlrpc import AuthenticatedXmlRpcProxy

XMLRPC_PORT = 9875
SOCKET_PORT = 9876
FREECAD_CMD_ENV = "FREECAD_CMD"
TEST_TOKEN = "e2e-release-test-token"  # noqa: S105


def _find_freecad_cmd() -> str | None:
    """Return the FreeCAD headless command to use."""
    env_cmd = os.environ.get(FREECAD_CMD_ENV)
    if env_cmd:
        return env_cmd
    candidates = [
        shutil.which("freecadcmd"),
        shutil.which("FreeCADCmd"),
        str(
            Path.home()
            / "freecad-appimage"
            / "squashfs-root"
            / "usr"
            / "bin"
            / "freecadcmd"
        ),
        "/usr/bin/freecadcmd",
        "/usr/local/bin/freecadcmd",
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


def _execute(proxy: AuthenticatedXmlRpcProxy, code: str) -> dict[str, Any]:
    """Execute Python code in FreeCAD and return the ``result`` payload."""
    response = proxy.execute(code)
    if not isinstance(response, dict) or not response.get("success"):
        raise AssertionError(f"FreeCAD execution failed: {response}")
    return response.get("result", {})


@pytest.fixture(scope="module")
def bridge_proxy() -> Any:
    """Start FreeCAD headless with the bridge and yield an authenticated proxy."""
    freecad_cmd = _find_freecad_cmd()
    if not freecad_cmd:
        pytest.skip("FreeCAD headless command not found; set FREECAD_CMD")

    if _is_port_open(XMLRPC_PORT) or _is_port_open(SOCKET_PORT):
        pytest.skip(
            f"Bridge ports {XMLRPC_PORT}/{SOCKET_PORT} are already in use; "
            "cannot run standalone E2E flow"
        )

    project_root = Path(__file__).resolve().parents[2]
    script_path = (
        project_root
        / "freecad"
        / "RobustMCPBridge"
        / "freecad_mcp_bridge"
        / "blocking_bridge.py"
    )
    assert script_path.exists(), f"Bridge script not found: {script_path}"

    env = os.environ.copy()
    env["FREECAD_BRIDGE_TOKEN"] = TEST_TOKEN
    env["FREECAD_MCP_TESTING"] = "1"
    # Use default ports for simplicity; the skip above ensures they are free
    env["FREECAD_XMLRPC_PORT"] = str(XMLRPC_PORT)
    env["FREECAD_SOCKET_PORT"] = str(SOCKET_PORT)
    # Do not write a real token file for this throwaway process
    env["FREECAD_BRIDGE_TOKEN_FILE"] = str(
        Path.home() / ".config" / "freecad-mcp" / "e2e-test-token"
    )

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
            # Bridge never came up; capture whatever FreeCAD printed for debugging
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
            print("FreeCAD stdout:", stdout)
            print("FreeCAD stderr:", stderr)
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        # Clean up any leftover token file
        token_file = Path(env["FREECAD_BRIDGE_TOKEN_FILE"])
        if token_file.exists():
            token_file.unlink()


@pytest.mark.standalone_freecad
@pytest.mark.integration
class TestE2EReleaseFlow:
    """Full end-to-end release flow against a real FreeCAD process."""

    def test_document_creation(self, bridge_proxy: AuthenticatedXmlRpcProxy) -> None:
        """Create a fresh document for the release flow."""
        result = _execute(
            bridge_proxy,
            """
import FreeCAD
name = "E2EReleaseDoc"
if name in FreeCAD.listDocuments():
    FreeCAD.closeDocument(name)
doc = FreeCAD.newDocument(name)
_result_ = {"name": doc.Name, "objects": len(doc.Objects)}
""",
        )
        assert result["name"] == "E2EReleaseDoc"

    def test_sketch_and_pad(self, bridge_proxy: AuthenticatedXmlRpcProxy) -> None:
        """Create a 40x20 profile and pad it to 10 mm."""
        result = _execute(
            bridge_proxy,
            """
import FreeCAD
import Part

doc = FreeCAD.getDocument("E2EReleaseDoc")
body = doc.addObject("PartDesign::Body", "Body")
sketch = body.newObject("Sketcher::SketchObject", "Profile")
lines = [
    Part.LineSegment(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(40, 0, 0)),
    Part.LineSegment(FreeCAD.Vector(40, 0, 0), FreeCAD.Vector(40, 20, 0)),
    Part.LineSegment(FreeCAD.Vector(40, 20, 0), FreeCAD.Vector(0, 20, 0)),
    Part.LineSegment(FreeCAD.Vector(0, 20, 0), FreeCAD.Vector(0, 0, 0)),
]
for line in lines:
    sketch.addGeometry(line, False)

pad = body.newObject("PartDesign::Pad", "Pad")
pad.Profile = sketch
pad.Length = 10
doc.recompute()

_result_ = {
    "pad_name": pad.Name,
    "pad_volume": pad.Shape.Volume,
    "valid": pad.Shape.isValid(),
}
""",
        )
        assert result["pad_name"] == "Pad"
        assert abs(result["pad_volume"] - 8000.0) < 1.0
        assert result["valid"] is True

    def test_pocket(self, bridge_proxy: AuthenticatedXmlRpcProxy) -> None:
        """Cut a cylindrical hole through the pad."""
        result = _execute(
            bridge_proxy,
            """
import FreeCAD
import Part

doc = FreeCAD.getDocument("E2EReleaseDoc")
pad = doc.getObject("Pad")

# Boolean cut as a stand-in for a PartDesign pocket (headless-safe)
hole_tool = Part.makeCylinder(3, 25, FreeCAD.Vector(20, 10, -5))
pocket_shape = pad.Shape.cut(hole_tool)
pocket = doc.addObject("Part::Feature", "Pocket")
pocket.Shape = pocket_shape
doc.recompute()

_result_ = {
    "pocket_name": pocket.Name,
    "pocket_volume": pocket.Shape.Volume,
    "valid": pocket.Shape.isValid(),
}
""",
        )
        assert result["pocket_name"] == "Pocket"
        # 40x20x10 box minus a 6 mm diameter cylinder through the middle (~pi*3^2*10)
        assert result["pocket_volume"] < 8000.0
        assert result["valid"] is True

    def test_boolean_fuse(self, bridge_proxy: AuthenticatedXmlRpcProxy) -> None:
        """Fuse a cylinder onto the pocketed part."""
        result = _execute(
            bridge_proxy,
            """
import FreeCAD
import Part

doc = FreeCAD.getDocument("E2EReleaseDoc")
pocket = doc.getObject("Pocket")

addon = Part.makeCylinder(5, 10, FreeCAD.Vector(40, 10, 0))
final_shape = pocket.Shape.fuse(addon)
final = doc.addObject("Part::Feature", "FinalPart")
final.Shape = final_shape
doc.recompute()

_result_ = {
    "final_name": final.Name,
    "final_volume": final.Shape.Volume,
    "valid": final.Shape.isValid(),
}
""",
        )
        assert result["final_name"] == "FinalPart"
        assert result["final_volume"] > 0.0
        assert result["valid"] is True

    def test_screenshot_headless(self, bridge_proxy: AuthenticatedXmlRpcProxy) -> None:
        """get_view fails gracefully in headless mode; GUI path is not available."""
        response = bridge_proxy.get_view(800, 600, "Isometric")
        assert isinstance(response, dict)
        assert response.get("success") is False
        assert "gui" in response.get("error", "").lower()

    def test_export_step_and_stl(
        self, bridge_proxy: AuthenticatedXmlRpcProxy, tmp_path: Path
    ) -> None:
        """Export the final part to STEP and STL."""
        step_path = tmp_path / "e2e_release.step"
        stl_path = tmp_path / "e2e_release.stl"
        fc_path = tmp_path / "e2e_release.FCStd"

        result = _execute(
            bridge_proxy,
            f"""
import FreeCAD
import Part
import os

doc = FreeCAD.getDocument("E2EReleaseDoc")
final = doc.getObject("FinalPart")

step_path = {str(step_path)!r}
stl_path = {str(stl_path)!r}
fc_path = {str(fc_path)!r}

final.Shape.exportStep(step_path)

import Mesh
mesh = Mesh.Mesh(final.Shape.tessellate(0.1))
mesh.write(stl_path)

doc.saveAs(fc_path)

_result_ = {{
    "step_exists": os.path.exists(step_path),
    "step_size": os.path.getsize(step_path) if os.path.exists(step_path) else 0,
    "stl_exists": os.path.exists(stl_path),
    "stl_size": os.path.getsize(stl_path) if os.path.exists(stl_path) else 0,
    "fcstd_exists": os.path.exists(fc_path),
}}
""",
        )
        assert result["step_exists"] is True
        assert result["step_size"] > 0
        assert result["stl_exists"] is True
        assert result["stl_size"] > 0
        assert result["fcstd_exists"] is True

    def test_reopen_and_validate(
        self, bridge_proxy: AuthenticatedXmlRpcProxy, tmp_path: Path
    ) -> None:
        """Reopen the saved FCStd and validate the geometry."""
        fc_path = tmp_path / "e2e_reopen.FCStd"

        # Save a fresh copy for this test (the previous one may be in the same tmp_path)
        _execute(
            bridge_proxy,
            f"""
import FreeCAD
doc = FreeCAD.getDocument("E2EReleaseDoc")
doc.saveAs({str(fc_path)!r})
_result_ = True
""",
        )

        result = _execute(
            bridge_proxy,
            f"""
import FreeCAD
import Part

fc_path = {str(fc_path)!r}
# Close the original document if still open to avoid a name collision
if "E2EReleaseDoc" in FreeCAD.listDocuments():
    FreeCAD.closeDocument("E2EReleaseDoc")

doc = FreeCAD.openDocument(fc_path)
final = doc.getObject("FinalPart")

# Validate with the same logic used by check_printability
shape = final.Shape
valid = bool(shape.isValid())
is_watertight = valid and shape.isClosed() and len(shape.Shells) <= 1

import Mesh
mesh = Mesh.Mesh(shape.tessellate(0.1))

_result_ = {{
    "reopened": True,
    "valid": valid,
    "is_watertight": is_watertight,
    "volume": shape.Volume,
    "mesh_facets": mesh.CountFacets,
    "mesh_is_solid": bool(mesh.isSolid()),
}}
""",
        )
        assert result["reopened"] is True
        assert result["valid"] is True
        assert result["is_watertight"] is True
        assert result["mesh_is_solid"] is True
        assert result["volume"] > 0.0

    def test_bridge_requires_token(
        self, bridge_proxy: AuthenticatedXmlRpcProxy
    ) -> None:
        """The XML-RPC execute endpoint rejects unauthenticated callers."""
        invalid_value = "wrong-token"
        raw_proxy = type(bridge_proxy)(
            f"http://localhost:{XMLRPC_PORT}", token=invalid_value
        )
        response = raw_proxy.execute("_result_ = True")
        assert isinstance(response, dict)
        assert response.get("success") is False
        assert "authentication" in response.get("stderr", "").lower()
