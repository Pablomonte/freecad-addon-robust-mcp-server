"""Integration tests for failures that the original project fixed first.

They run the MCP tools against a running FreeCAD, with or without interface.

To run these tests:
    just testing::integration-headless-release
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from freecad_mcp.bridge.socket import SocketBridge
from freecad_mcp.bridge.xmlrpc import XmlRpcBridge
from freecad_mcp.config import get_config
from freecad_mcp.tools import register_all_tools

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

pytestmark = pytest.mark.integration

DOCUMENT = "UpstreamFixes"


@pytest.fixture(params=["xmlrpc", "socket"])
async def bridge(request: pytest.FixtureRequest) -> AsyncIterator[Any]:
    """Return a connected bridge of each kind, with a new document."""
    config = get_config()
    connected: XmlRpcBridge | SocketBridge
    if request.param == "xmlrpc":
        connected = XmlRpcBridge(host=config.socket_host, port=config.xmlrpc_port)
    else:
        connected = SocketBridge(host=config.socket_host, port=config.socket_port)
    await connected.connect()
    await connected.create_document(DOCUMENT)
    try:
        yield connected
    finally:
        await connected.execute_python(
            f"if {DOCUMENT!r} in FreeCAD.listDocuments():\n"
            f"    FreeCAD.closeDocument({DOCUMENT!r})"
        )
        await connected.disconnect()


@pytest.fixture
def tools(bridge: Any) -> dict[str, Any]:
    """Return the MCP tools by name."""
    registered: dict[str, Any] = {}
    mcp = MagicMock()
    mcp.tool = lambda *_, **__: lambda f: registered.setdefault(f.__name__, f)

    async def get_bridge() -> Any:
        return bridge

    register_all_tools(mcp, get_bridge, enable_unsafe_tools=True)
    return registered


async def run(bridge: Any, code: str) -> Any:
    """Run code in FreeCAD and return its result."""
    result = await bridge.execute_python(code)
    assert result.success, result.error_traceback
    return result.result


async def rectangle(tools: dict[str, Any], body: str, x: float = 5) -> str:
    """Draw a rectangle on the XY plane of a new Body and return the sketch."""
    created = await tools["create_partdesign_body"](name=body)
    sketch = await tools["create_sketch"](body_name=created["name"])
    await tools["add_sketch_rectangle"](
        sketch_name=sketch["name"], x=x, y=0, width=10, height=10
    )
    return str(sketch["name"])


async def test_sketch_reports_its_degrees_of_freedom(tools: dict[str, Any]) -> None:
    """A line without constraints can move in four ways."""
    body = await tools["create_partdesign_body"](name="Body")
    sketch = await tools["create_sketch"](body_name=body["name"])
    await tools["add_sketch_line"](sketch_name=sketch["name"], x1=0, y1=0, x2=9, y2=5)
    info = await tools["get_sketch_info"](sketch_name=sketch["name"])
    assert info["dof"] == 4
    assert info["fully_constrained"] is False


async def test_links_are_inspected(bridge: Any, tools: dict[str, Any]) -> None:
    """Objects that point to others, or without shape, can be inspected."""
    await run(
        bridge,
        """
doc = FreeCAD.ActiveDocument
cut = doc.addObject("Part::Cut", "Cut")
cut.Base = doc.addObject("Part::Box", "Block")
cut.Tool = doc.addObject("Part::Cylinder", "Hole")
cut.addProperty("App::PropertyLinkSub", "Edges")
cut.Edges = (cut.Base, ["Edge1", "Edge2"])
doc.addObject("Part::Feature", "Empty")
doc.recompute()
""",
    )
    cut = await tools["inspect_object"](object_name="Cut")
    assert cut["properties"]["Base"]["name"] == "Block"
    assert cut["properties"]["Edges"][0]["name"] == "Block"
    assert cut["properties"]["Edges"][1] == ["Edge1", "Edge2"]
    assert cut["shape_info"]["shape_type"]
    empty = await tools["inspect_object"](object_name="Empty")
    assert empty["name"] == "Empty"


async def test_document_stays_open_if_it_cannot_be_saved(
    bridge: Any, tools: dict[str, Any], tmp_path: Path
) -> None:
    """Closing with changes must not lose them when the file cannot be written."""
    folder = tmp_path / "read_only"
    folder.mkdir()
    await tools["save_document"](path=str(folder / "part.FCStd"))
    await tools["create_box"](name="Unsaved")
    folder.chmod(0o500)
    try:
        with pytest.raises(ValueError, match="Failed to open file"):
            await tools["close_document"](doc_name=DOCUMENT, save_changes=True)
    finally:
        folder.chmod(0o700)
    names = await run(
        bridge,
        f"_result_ = [o.Name for o in FreeCAD.getDocument({DOCUMENT!r}).Objects]",
    )
    assert "Unsaved" in names


async def test_save_and_close_keeps_the_changes(
    bridge: Any, tools: dict[str, Any], tmp_path: Path
) -> None:
    """The saved file has the last changes."""
    path = str(tmp_path / "part.FCStd")
    await tools["save_document"](path=path)
    await tools["create_box"](name="Late")
    closed = await tools["close_document"](doc_name=DOCUMENT, save_changes=True)
    assert closed == {"success": True, "saved": True}
    names = await run(
        bridge,
        f"""
doc = FreeCAD.openDocument({path!r})
_result_ = [o.Name for o in doc.Objects]
FreeCAD.closeDocument(doc.Name)
""",
    )
    assert "Late" in names


async def test_recompute_reports_broken_objects(
    bridge: Any, tools: dict[str, Any]
) -> None:
    """FreeCAD does not raise when an object cannot be computed."""
    await run(
        bridge,
        """
doc = FreeCAD.ActiveDocument
fillet = doc.addObject("Part::Fillet", "Broken")
fillet.Base = doc.addObject("Part::Box", "Box")
fillet.Edges = [(1, 500.0, 500.0)]
""",
    )
    result = await tools["recompute_document"]()
    assert result["success"] is False
    assert [obj["name"] for obj in result["invalid_objects"]] == ["Broken"]


async def test_second_body_revolves_around_its_own_axis(
    bridge: Any, tools: dict[str, Any]
) -> None:
    """The axes of the second Body are called `Z_Axis001`, and so on."""
    await rectangle(tools, "First")
    sketch = await rectangle(tools, "Second")
    revolution = await tools["revolution_sketch"](sketch_name=sketch, axis="Base_Y")
    # Rectangle from x = 5 to x = 15, 10 mm high
    assert revolution["volume"] == pytest.approx(3.14159265 * (225 - 25) * 10, rel=1e-4)
    axis = await run(
        bridge,
        f"""
obj = FreeCAD.ActiveDocument.getObject({revolution["name"]!r})
_result_ = [obj.ReferenceAxis[0].Name, obj.ReferenceAxis[0].Role,
            obj.ReferenceAxis[0].InList[0].InList[0].Name]
""",
    )
    assert axis[1:] == ["Y_Axis", "Second"]


async def test_second_body_patterns_and_mirrors(tools: dict[str, Any]) -> None:
    """Patterns and mirrors also use the origin of their own Body."""
    await rectangle(tools, "First")
    pad = await tools["pad_sketch"](
        sketch_name=await rectangle(tools, "Second"), length=5
    )
    linear = await tools["linear_pattern"](
        feature_name=pad["name"], direction="X", length=8, occurrences=2
    )
    assert linear["volume"] == pytest.approx(18 * 10 * 5)
    await rectangle(tools, "Third")
    pad = await tools["pad_sketch"](
        sketch_name=await rectangle(tools, "Fourth", 0), length=5
    )
    mirror = await tools["mirrored_feature"](feature_name=pad["name"], plane="YZ")
    assert mirror["volume"] == pytest.approx(20 * 10 * 5)


async def test_second_body_sketches_and_datums(
    bridge: Any, tools: dict[str, Any]
) -> None:
    """Sketches and datums are attached to the origin of their own Body."""
    await tools["create_partdesign_body"](name="First")
    await tools["create_partdesign_body"](name="Second")
    made = [
        await tools["create_sketch"](body_name="Second", plane="XZ_Plane"),
        await tools["create_datum_plane"](
            body_name="Second", base_plane="YZ_Plane", offset=7
        ),
        await tools["create_datum_line"](body_name="Second", base_axis="Y_Axis"),
        await tools["create_datum_point"](body_name="Second", position=[1, 2, 3]),
    ]
    for item in made:
        support, valid = await run(
            bridge,
            f"""
obj = FreeCAD.ActiveDocument.getObject({item["name"]!r})
support = [s[0] for s in obj.AttachmentSupport]
origin = FreeCAD.ActiveDocument.getObject("Second").Origin
_result_ = [[s.Name for s in support if s in [origin, *origin.OriginFeatures]],
            obj.isValid()]
""",
        )
        assert support, item
        assert valid, item


async def test_datum_line_follows_its_axis(bridge: Any, tools: dict[str, Any]) -> None:
    """The line has the direction of the axis it was created from."""
    await tools["create_partdesign_body"](name="Body")
    for axis, expected in (("X", [1, 0, 0]), ("Y", [0, 1, 0]), ("Z", [0, 0, 1])):
        line = await tools["create_datum_line"](
            body_name="Body", base_axis=f"{axis}_Axis"
        )
        direction = await run(
            bridge,
            f"""
line = FreeCAD.ActiveDocument.getObject({line["name"]!r})
_result_ = [abs(round(v, 6)) for v in line.Placement.Rotation.multVec(
    FreeCAD.Vector(0, 0, 1))]
""",
        )
        assert direction == expected


async def test_symmetric_pocket(tools: dict[str, Any]) -> None:
    """The cut goes to both sides of the sketch."""
    pad = await tools["pad_sketch"](
        sketch_name=await rectangle(tools, "Body", 0), length=10, symmetric=True
    )
    sketch = await tools["create_sketch"](body_name="Body")
    await tools["add_sketch_rectangle"](
        sketch_name=sketch["name"], x=2, y=2, width=5, height=5
    )
    pocket = await tools["pocket_sketch"](
        sketch_name=sketch["name"], length=4, symmetric=True
    )
    assert pocket["volume"] == pytest.approx(pad["volume"] - 5 * 5 * 4)


async def test_elliptical_arc(bridge: Any, tools: dict[str, Any]) -> None:
    """A quarter of an ellipse goes from one semi-axis to the other."""
    body = await tools["create_partdesign_body"](name="Body")
    sketch = (await tools["create_sketch"](body_name=body["name"]))["name"]
    arc = await tools["add_sketch_arc_ellipse"](
        sketch_name=sketch,
        center_x=1,
        center_y=2,
        major_angle=0,
        major_radius=10,
        minor_radius=5,
        start_angle=0,
        end_angle=90,
    )
    points = await run(
        bridge,
        f"""
arc = FreeCAD.ActiveDocument.getObject({sketch!r}).Geometry[{arc["geometry_index"]}]
_result_ = [round(v, 6) for p in (arc.StartPoint, arc.EndPoint) for v in (p.x, p.y)]
""",
    )
    assert points == [11, 2, 1, 7]


async def test_timed_out_request_does_not_run_later(bridge: Any) -> None:
    """Code whose caller gave up while it was in the queue must not run."""
    job = await bridge.start_job("import time; time.sleep(2.5)", "busy")
    await asyncio.sleep(0.4)
    late = await bridge.execute_python(
        'FreeCAD.ActiveDocument.addObject("Part::Box", "TooLate")', timeout_ms=1000
    )
    assert not late.success
    await asyncio.sleep(2)
    assert (await bridge.get_job(job)).state == "succeeded"
    names = await run(
        bridge, "_result_ = [o.Name for o in FreeCAD.ActiveDocument.Objects]"
    )
    assert "TooLate" not in names


async def test_text_becomes_a_sketch_that_can_be_padded(
    bridge: Any, tools: dict[str, Any]
) -> None:
    """The outline of a letter keeps its holes and its curves."""
    text = await tools["draft_shapestring"](text="B8", size=20)
    area = await run(
        bridge,
        f"_result_ = FreeCAD.ActiveDocument.getObject({text['name']!r}).Shape.Area",
    )
    body = await tools["create_partdesign_body"](name="Body")
    sketch = await tools["draft_shapestring_to_sketch"](
        shapestring_name=text["name"], body_name=body["name"]
    )
    pad = await tools["pad_sketch"](sketch_name=sketch["name"], length=2)
    assert pad["volume"] == pytest.approx(area * 2, rel=1e-3)


@pytest.mark.parametrize("name", ["it's", 'a "b"', "back\\slash", "{x}"])
async def test_missing_names_are_quoted(tools: dict[str, Any], name: str) -> None:
    """Names with quotes or braces reach FreeCAD as text, not as code."""
    for tool, arguments in (
        ("inspect_object", {"object_name": name}),
        ("get_sketch_info", {"sketch_name": name}),
        ("delete_object", {"object_name": name}),
        ("pad_sketch", {"sketch_name": name, "length": 1}),
        ("spreadsheet_get_cell", {"spreadsheet_name": name, "cell": "A1"}),
    ):
        with pytest.raises(ValueError, match=r".") as error:
            await tools[tool](**arguments)
        assert "SyntaxError" not in str(error.value), tool
        assert "NameError" not in str(error.value), tool


async def test_console_output(bridge: Any, tools: dict[str, Any]) -> None:
    """The Report view is read, or the tool says that there is none."""
    gui = await run(bridge, "_result_ = bool(FreeCAD.GuiUp)")
    await run(bridge, r'FreeCAD.Console.PrintWarning("marker for the test\n")')
    if gui:
        await asyncio.sleep(0.5)
        lines = await tools["get_console_output"](lines=20)
        assert any("marker for the test" in line for line in lines)
    else:
        with pytest.raises(RuntimeError, match="unavailable"):
            await tools["get_console_output"](lines=20)
