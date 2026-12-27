"""End-to-end test of jobs, assembly and fabrication tools in a real FreeCAD.

Runs twice, with and without GUI. The model is small and its answers are known
by hand: a panel with a through hole, a blind one and an opening, inside two
groups that are moved and turned; a block that overlaps it; and an arm that hits
a post at 90 degrees.

Set ``FREECAD_GUI_CMD`` and ``FREECAD_CMD`` if FreeCAD is not in the PATH.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from freecad_mcp.bridge.socket import SocketBridge
from freecad_mcp.bridge.xmlrpc import XmlRpcBridge
from freecad_mcp.tools import register_all_tools

from .managed_freecad import ManagedFreeCADProcess, find_freecad_binary

pytestmark = pytest.mark.standalone_freecad

XMLRPC_PORT, SOCKET_PORT = 9895, 9896
TOKEN = "e2e-fabrication-token"  # noqa: S105
BRIDGE = (
    Path(__file__).parents[2] / "freecad" / "RobustMCPBridge" / "freecad_mcp_bridge"
)

MODEL = """
import FreeCAD, Part
V = FreeCAD.Vector
for name in list(FreeCAD.listDocuments()):
    FreeCAD.closeDocument(name)
doc = FreeCAD.newDocument("Fab")
root = doc.addObject("App::Part", "machine")
root.Placement = FreeCAD.Placement(V(100, 50, 20), FreeCAD.Rotation(V(0, 0, 1), 30))
frame = doc.addObject("App::Part", "frame")
root.addObject(frame)
frame.Placement = FreeCAD.Placement(V(5, 0, 0), FreeCAD.Rotation(V(1, 0, 0), 90))

def add(group, name, shape, label=None):
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = shape
    obj.Label = label or name
    if group:
        group.addObject(obj)
    return obj

panel = Part.makeBox(200, 100, 18)
panel = panel.cut(Part.makeCylinder(5, 40, V(30, 20, -5)))
panel = panel.cut(Part.makeCylinder(4, 13, V(170, 80, 5)))
panel = panel.cut(Part.makeBox(40, 20, 40, V(80, 40, -5)))
add(frame, "panel", panel, "Side panel")
add(frame, "block", Part.makeBox(10, 10, 10, V(0, 0, 16)))   # 2 mm into the panel
screws = doc.addObject("App::Part", "screws")
for i in range(3):
    s = add(screws, "screw_%d" % i, Part.makeCylinder(2, 10))
    s.Placement = FreeCAD.Placement(V(500 + 20 * i, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 25 * i))
add(None, "arm", Part.makeBox(100, 10, 10, V(0, -5, 800)))
add(None, "post", Part.makeBox(10, 10, 50, V(-5, 60, 790)))
doc.recompute()
_result_ = [o.Name for o in doc.Objects]
"""


@pytest.fixture(scope="module", params=["gui", "headless"])
def mode(request, tmp_path_factory):
    """Run FreeCAD with the bridge in each mode."""
    gui = request.param == "gui"
    binary = find_freecad_binary(gui=gui)
    if binary is None:
        pytest.skip("FreeCAD binary not found")
    if gui and not os.environ.get("DISPLAY"):
        pytest.skip("No display")
    assert binary is not None  # skip() does not return
    script = BRIDGE / ("startup_bridge.py" if gui else "blocking_bridge.py")
    home = tmp_path_factory.mktemp("freecad-home")
    process = ManagedFreeCADProcess(
        binary,
        script,
        token=TOKEN,
        xmlrpc_port=XMLRPC_PORT,
        socket_port=SOCKET_PORT,
        extra_env={"FREECAD_USER_HOME": str(home)},
    )
    with process:
        process.wait_for_bridge(timeout=90)
        yield request.param


@pytest.fixture
async def tools(mode, monkeypatch, tmp_path):  # noqa: ARG001
    """Return the registered tools, connected to a fresh model."""
    monkeypatch.setenv("FREECAD_WORKSPACE_ROOT", str(tmp_path))
    bridge = XmlRpcBridge(port=XMLRPC_PORT, token=TOKEN)
    await bridge.connect()
    registered = {}

    def tool(name=None):
        def wrapper(func):
            registered[name or func.__name__] = func
            return func

        return wrapper

    mcp = MagicMock()
    mcp.tool = tool

    async def get_bridge():
        return bridge

    register_all_tools(mcp, get_bridge, enable_unsafe_tools=True)
    model = await bridge.execute_python(MODEL)
    assert model.success, model.error_traceback
    return registered


async def test_job_reports_progress_result_and_failure(tools):
    job = await tools["start_python_job"](
        code="import time\nprint('hi')\ntime.sleep(N)\n_result_ = {'big': 2**40}",
        variables={"N": 1.5},
        label="nap",
    )
    for _ in range(50):
        state = (await tools["get_job_status"](job["job_id"]))["state"]
        if state != "queued":
            break
        await asyncio.sleep(0.1)
    assert state == "running"
    done = await tools["wait_for_job"](job["job_id"], 20)
    assert done["state"] == "succeeded"
    assert done["result"] == {"big": 2**40}
    assert done["stdout"] == "hi\n"

    job = await tools["start_python_job"](code="import sys\nsys.exit(3)")
    failed = await tools["wait_for_job"](job["job_id"], 20)
    assert (failed["state"], failed["error_type"]) == ("failed", "SystemExit")
    assert len(await tools["list_jobs"]()) >= 2  # and FreeCAD is still there


@pytest.mark.usefixtures("mode")
async def test_jobs_over_socket():
    bridge = SocketBridge(port=SOCKET_PORT, token=TOKEN)
    await bridge.connect()
    try:
        job_id = await bridge.start_job("_result_ = 6 * 7", "sum")
        for _ in range(50):
            job = await bridge.get_job(job_id)
            if job.finished:
                break
            await asyncio.sleep(0.1)
        assert (job.state, job.result) == ("succeeded", 42)
    finally:
        await bridge.disconnect()


async def test_timeout_is_honoured(tools):
    slow = await tools["execute_python"]("import time; time.sleep(1)", timeout_ms=200)
    assert slow["error_type"] == "TimeoutError"


@pytest.mark.parametrize("tool", ["export_step", "export_stl", "export_iges"])
async def test_exports_keep_group_placements(tools, tmp_path, tool):
    """The panel stands upright and turned: its local box would be 200 x 100 x 18."""
    path = str(tmp_path / f"panel.{tool.split('_')[1]}")
    await tools[tool](path, object_names=["panel"])
    reader = "Mesh.Mesh" if tool == "export_stl" else "Part.read"
    box = await tools["execute_python"](
        f"import Mesh, Part\nb = {reader}({path!r}).BoundBox\n"
        "_result_ = [b.XLength, b.YLength, b.ZLength, b.ZMin]"
    )
    # 200 and 18 turned 30 degrees; the 100 mm side is vertical, from Z = 20
    assert box["result"] == pytest.approx([182.205, 115.588, 100, 20], abs=0.05)


async def test_verified_step(tools, tmp_path, mode):
    report = await tools["export_verified_step"](
        str(tmp_path / "all.step"),
        exclude=["screws"],
        manifest_path=str(tmp_path / "all.json"),
    )
    assert report["verified"], report["problems"]
    assert (report["object_count"], report["solid_count"]) == (4, 4)
    assert report["colors"] is (mode == "gui")
    manifest = json.loads((tmp_path / "all.json").read_text())
    assert {s["object"] for s in manifest["solids"]} == {
        "panel",
        "block",
        "arm",
        "post",
    }


async def test_interferences(tools):
    report = await tools["check_interferences"]()
    # Same group: reported apart, with the exact volume
    assert report["clean"]
    assert [r["volume_mm3"] for r in report["same_component"]] == [pytest.approx(200)]
    report = await tools["check_interferences"](accepted_pairs=[["block", "pan"]])
    assert (len(report["accepted"]), report["same_component"]) == (1, [])


async def test_motion_clearance(tools):
    def sweep(stop):
        return tools["check_motion_clearance"](
            ["arm"], [0, 0, 0], [0, 0, 1], 0, stop, 5, fixed=["post"], clearance_mm=40
        )

    free = await sweep(60)
    assert free["clean"]
    assert free["tightest"]["position"] == 60
    hit = await sweep(90)
    assert not hit["clean"]
    assert hit["colliding_positions"][-1] == 90
    assert hit["collisions"][-1]["volume_mm3"] == pytest.approx(1000)


async def test_parts_list_joins_turned_copies(tools, tmp_path):
    report = await tools["get_parts_list"](csv_path=str(tmp_path / "parts.csv"))
    quantities = {p["component"]: p["quantity"] for p in report["parts"]}
    assert quantities["screws"] == 3
    assert (report["piece_count"], report["distinct"]) == (7, 5)
    assert len((tmp_path / "parts.csv").read_text().splitlines()) == 6


async def test_face_dxf_tells_through_from_blind(tools, tmp_path):
    path = str(tmp_path / "panel.dxf")
    report = await tools["export_face_dxf"]("panel", path, face_number=None)
    if not any("HOLE" in h["layer"] for h in report["holes"]):
        # The largest faces tie: take the one drilled
        for number in range(1, 20):
            report = await tools["export_face_dxf"]("panel", path, face_number=number)
            if len(report["holes"]) == 2:
                break
    assert sorted(report["size_mm"]) == [100, 200]
    assert {h["layer"] for h in report["holes"]} == {"THROUGH_D10", "HOLE_D8_P13"}
    assert report["layers"]["CUT"] == 8  # outline and rectangular opening
    assert report["texts"][-1] == "Side panel"

    # FreeCAD reads back every entity but the texts, off by default
    expected = sum(n for k, n in report["entities"].items() if k != "TEXT")
    read = await tools["execute_python"](
        # Without this, a new FreeCAD profile waits forever on a modal dialog
        "prefs = 'User parameter:BaseApp/Preferences/Mod/Draft'\n"
        "FreeCAD.ParamGet(prefs).SetBool('dxfShowDialog', False)\n"
        f"import importDXF\nimportDXF.open({path!r})\n"
        "_result_ = sum(1 for o in FreeCAD.ActiveDocument.Objects if hasattr(o, 'Shape') "
        "and not o.Shape.isNull() and not hasattr(o, 'Group'))",
        60000,
    )
    assert read["success"], read["error_traceback"]
    assert read["result"] >= expected


async def test_viewer(tools, tmp_path):
    arm = {"type": "rotate", "point": [0, 0, 0], "axis": [0, 0, 1]}
    report = await tools["export_html_viewer"](
        str(tmp_path / "view.html"),
        [{"name": "Arm", "objects": ["arm"], "motion": arm}, {"name": "Rest"}],
        "Demo </script>",
        control={"min": 0, "max": 60},
        simplify=["screws"],
    )
    html = (tmp_path / "view.html").read_text()
    assert report["groups"].keys() == {"Arm", "Rest"}
    assert "/*__DATA__*/null" not in html
    assert "/*__THREE__*/" not in html
    assert html.count("</script>") == 2


async def test_renders(tools, tmp_path, mode):
    report = await tools["render_views"](
        str(tmp_path / "img"),
        [
            {"name": "all"},
            {"name": "panel", "objects": ["panel"], "direction": "isometric_below"},
        ],
        colors={"pan": [0.8, 0.3, 0.2]},
    )
    if mode == "headless":
        assert not report["success"]
        return
    from PIL import Image

    assert [v["file"] for v in report["views"]] == ["all.png", "panel.png"]
    with Image.open(tmp_path / "img" / "panel.png") as image:
        colors = {p for _, p in image.convert("RGB").getcolors(1 << 24)}
    assert any(r > 1.5 * g for r, g, _ in colors)  # painted
    state = await tools["execute_python"](
        "v = FreeCAD.ActiveDocument.getObject('panel').ViewObject\n"
        "_result_ = [v.Visibility, v.ShapeColor[0] > 1.5 * v.ShapeColor[1]]"
    )
    assert state["result"] == [True, False]  # and left as it was
