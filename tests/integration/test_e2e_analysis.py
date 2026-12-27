"""End-to-end test of structural analysis and printability in a real FreeCAD.

The parts have answers known from formulas: a cantilever bar, inside a group
that is moved and turned, a block under pressure and a tube. The box with thin
walls used to pass the printability check.

Set ``FREECAD_CMD`` if FreeCAD is not in the PATH. Gmsh and CalculiX are needed.
"""

import math
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from freecad_mcp.bridge.xmlrpc import XmlRpcBridge
from freecad_mcp.fem.mesh import read_msh
from freecad_mcp.fem.solver import read_frd, von_mises
from freecad_mcp.tools import register_all_tools

from .managed_freecad import ManagedFreeCADProcess, find_freecad_binary

pytestmark = pytest.mark.standalone_freecad

XMLRPC_PORT, SOCKET_PORT = 9897, 9898
TOKEN = "e2e-analysis-token"  # noqa: S105
SCRIPT = (
    Path(__file__).parents[2]
    / "freecad/RobustMCPBridge/freecad_mcp_bridge/blocking_bridge.py"
)

MODEL = """
import FreeCAD, Part
V = FreeCAD.Vector
for name in list(FreeCAD.listDocuments()):
    FreeCAD.closeDocument(name)
doc = FreeCAD.newDocument("Fem")
group = doc.addObject("App::Part", "group")
group.Placement = FreeCAD.Placement(V(100, 50, 20), FreeCAD.Rotation(V(0, 0, 1), 90))

def add(name, shape):
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = shape
    return obj

group.addObject(add("bar", Part.makeBox(150, 20, 8)))     # along global Y
add("block", Part.makeBox(20, 20, 20))
add("tube", Part.makeCylinder(20, 80).cut(Part.makeCylinder(10, 80)))
add("shell", Part.makeBox(100, 60, 30).cut(Part.makeBox(99.4, 59.4, 29.7, V(.3, .3, .3))))
add("near_edge", Part.makeBox(40, 40, 10).cut(Part.makeCylinder(3, 10, V(3.5, 20, 0))))
add("pair", Part.makeCompound([Part.makeBox(1, 1, 1), Part.makeBox(1, 1, 1, V(5, 0, 0))]))
_result_ = True
"""


@pytest.fixture(scope="module")
def freecad(tmp_path_factory):
    """Run FreeCAD without interface."""
    binary = find_freecad_binary(gui=False)
    if binary is None:
        pytest.skip("FreeCAD binary not found")
    assert binary is not None  # skip() does not return
    process = ManagedFreeCADProcess(
        binary,
        SCRIPT,
        token=TOKEN,
        xmlrpc_port=XMLRPC_PORT,
        socket_port=SOCKET_PORT,
        extra_env={"FREECAD_USER_HOME": str(tmp_path_factory.mktemp("home"))},
    )
    with process:
        process.wait_for_bridge(timeout=90)
        yield


@pytest.fixture
async def tools(freecad, monkeypatch, tmp_path):  # noqa: ARG001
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

    register_all_tools(mcp, get_bridge)
    model = await bridge.execute_python(MODEL)
    assert model.success, model.error_traceback
    return registered


needs_solvers = pytest.mark.skipif(
    not (shutil.which("gmsh") and shutil.which("ccx")),
    reason="Gmsh and CalculiX are not installed",
)


async def face_towards(tools, name, normal):
    """Return the flat face that looks in a direction."""
    faces = (await tools["list_faces"](name))["faces"]
    return next(
        f["face"]
        for f in faces
        if "normal" in f and math.dist(f["normal"], normal) < 1e-3
    )


async def test_list_faces_uses_global_coordinates(tools):
    root = await face_towards(tools, "bar", [0, -1, 0])
    faces = {f["face"]: f for f in (await tools["list_faces"]("bar"))["faces"]}
    assert faces[root]["center"] == pytest.approx([90, 50, 24])
    tube = (await tools["list_faces"]("tube"))["faces"]
    holes = {f["diameter"]: f["is_hole"] for f in tube if "diameter" in f}
    assert holes == {40: False, 20: True}


@needs_solvers
async def test_cantilever_bends_as_the_formula_says(tools, tmp_path):
    root = await face_towards(tools, "bar", [0, -1, 0])
    tip = await face_towards(tools, "bar", [0, 1, 0])
    report = await tools["run_static_analysis"](
        "bar",
        [root],
        [{"faces": [tip], "force": [0, 0, -1]}],
        print_direction=[0, 0, 1],
        output_dir=str(tmp_path / "out"),
    )
    inertia = 20 * 8**3 / 12
    assert report["max_displacement_mm"] == pytest.approx(
        150**3 / (3 * 3500 * inertia), rel=0.02
    )
    bending = 150 * 4 / inertia
    # Outside the clamp, whose 1.5 elements take off some of the lever arm
    assert report["max_von_mises_away_from_supports_mpa"] == pytest.approx(
        bending, rel=0.1
    )
    assert report["max_at_support"]
    assert report["reaction_n"] == pytest.approx([0, 0, 1], abs=1e-3)
    assert report["mass_g"] == pytest.approx(29.76)
    assert 40 < report["safety_factor"] < 75
    assert (tmp_path / "out" / "static.frd").exists()


@needs_solvers
async def test_cantilever_vibrates_as_the_formula_says(tools):
    root = await face_towards(tools, "bar", [0, -1, 0])
    report = await tools["run_modal_analysis"]("bar", [root], modes=3)
    slope = 1.8751**2 / (2 * math.pi) * math.sqrt(3.5e9 / (12 * 1240)) / 0.15**2
    first, second, _ = report["modes"]
    assert first["frequency_hz"] == pytest.approx(slope * 0.008, rel=0.02)
    assert second["frequency_hz"] == pytest.approx(slope * 0.020, rel=0.03)
    assert first["movement"]["z"] > 0.95
    assert second["movement"]["x"] > 0.95


@needs_solvers
async def test_pressure_and_weight_balance_the_reactions(tools):
    down = await face_towards(tools, "block", [0, 0, -1])
    up = await face_towards(tools, "block", [0, 0, 1])
    side = await face_towards(tools, "block", [1, 0, 0])
    pressed = await tools["run_static_analysis"](
        "block",
        [down],
        [{"faces": [up], "pressure_mpa": 2}, {"faces": [side], "pressure_mpa": 1}],
        material="STEEL_S235",
        print_direction=[0, 0, 1],
    )
    # The loaded side shares an edge with the support
    assert pressed["applied_force_n"] == pytest.approx([-400, 0, -800], rel=1e-3)
    assert pressed["reaction_n"] == pytest.approx([400, 0, 800], rel=1e-3, abs=0.01)
    assert not any("balance" in w for w in pressed["warnings"])

    weight = await tools["run_static_analysis"](
        "block", [down], material="STEEL_S235", acceleration=[0, 0, -9.81]
    )
    assert weight["reaction_n"][2] == pytest.approx(0.0628 * 9.81, rel=1e-3)
    assert not any("balance" in w for w in weight["warnings"])


@needs_solvers
async def test_pressure_inside_a_tube(tools, tmp_path):
    """Curved faces: Lame's solution, halfway between the clamp and the free end."""
    faces = (await tools["list_faces"]("tube"))["faces"]
    hole = next(f["face"] for f in faces if f.get("is_hole"))
    end = await face_towards(tools, "tube", [0, 0, -1])
    report = await tools["run_static_analysis"](
        "tube",
        [end],
        [{"faces": [hole], "pressure_mpa": 10}],
        material="STEEL_S235",
        element_size_mm=3,
        output_dir=str(tmp_path),
    )
    assert report["applied_force_n"] == pytest.approx([0, 0, 0], abs=1)
    nodes = read_msh(tmp_path / "shape.msh").nodes
    moved = read_frd(tmp_path / "static.frd", "DISP")[0]
    stress = read_frd(tmp_path / "static.frd", "STRESS")[0]
    bore = [
        n
        for n, (x, y, z) in nodes.items()
        if abs(math.hypot(x, y) - 10) < 1e-3 and 35 < z < 45
    ]
    assert len(bore) > 10
    outwards = [
        (moved[n][0] * nodes[n][0] + moved[n][1] * nodes[n][1]) / 10 for n in bore
    ]
    # p a / E ((b2 + a2) / (b2 - a2) + nu)
    expected = 10 * 10 / 210000 * (500 / 300 + 0.3)
    assert sum(outwards) / len(bore) == pytest.approx(expected, rel=0.01)
    # Hoop p (b2 + a2) / (b2 - a2), radial -p, axial 0
    peaks = [
        von_mises((s[0], s[1], s[2], s[3], s[4], s[5]))
        for s in map(stress.get, bore)
        if s
    ]
    worst = math.fsum(peaks) / len(bore)
    hoop = 10 * 500 / 300
    assert worst == pytest.approx(math.sqrt(hoop**2 + 100 + 10 * hoop), rel=0.02)


@needs_solvers
async def test_rejects_what_it_cannot_analyze(tools):
    with pytest.raises(ValueError, match="2 solids"):
        await tools["run_modal_analysis"]("pair", ["Face1"])
    with pytest.raises(ValueError, match="Face1 to Face6"):
        await tools["run_modal_analysis"]("block", ["Face9"])


async def test_printability_measures_real_walls(tools):
    check = tools["check_printability"]
    shell = await check("shell")
    assert shell["wall_thickness_estimate"] == pytest.approx(0.3, abs=0.01)
    assert any("below threshold" in w for w in shell["warnings"])

    edge = await check("near_edge")
    assert edge["wall_thickness_estimate"] == pytest.approx(0.5, abs=0.15)
    assert edge["thinnest_at"][0] < 1

    block = await check(
        "block", min_wall_thickness=20, printer_volume=[300, 300, 300], material="PLA"
    )
    assert block["is_valid"]
    assert block["warnings"] == []
    assert block["fits_printer"]
    assert block["solid_mass_g"] == pytest.approx(9.92)

    bar = await check("bar", printer_volume=[100, 100, 200])
    assert not bar["fits_printer"]
    assert "another side" in bar["warnings"][-1]
