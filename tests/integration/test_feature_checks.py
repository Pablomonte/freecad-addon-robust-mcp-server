"""Integration tests for parts that FreeCAD cannot compute, and for `build_part`.

They run the MCP tools against a running FreeCAD, with or without interface. FreeCAD
does not raise when a feature fails, and the tools used to report it as done.

To run these tests:
    just testing::integration-headless-release
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from freecad_mcp.bridge.xmlrpc import XmlRpcBridge
from freecad_mcp.config import get_config
from freecad_mcp.tools.documents import register_document_tools
from freecad_mcp.tools.export import register_export_tools
from freecad_mcp.tools.objects import register_object_tools
from freecad_mcp.tools.partdesign import register_partdesign_tools
from freecad_mcp.tools.parts import register_part_tools

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

pytestmark = pytest.mark.integration

DOCUMENT = "FeatureChecks"
BLOCK = {"x": 0, "y": 0, "width": 30, "height": 30}
BLOCK_VOLUME = 30 * 30 * 35


@pytest.fixture
async def tools() -> AsyncIterator[dict[str, Any]]:
    """Return the tools by name, with a new document that has an empty Body."""
    config = get_config()
    bridge = XmlRpcBridge(host=config.socket_host, port=config.xmlrpc_port)
    await bridge.connect()
    registered: dict[str, Any] = {}
    mcp = MagicMock()
    mcp.tool = lambda: lambda f: registered.setdefault(f.__name__, f)

    async def get_bridge() -> XmlRpcBridge:
        return bridge

    for register in (
        register_document_tools,
        register_export_tools,
        register_object_tools,
        register_partdesign_tools,
        register_part_tools,
    ):
        register(mcp, get_bridge)
    await registered["create_document"](name=DOCUMENT)
    await registered["create_partdesign_body"](name="Body", doc_name=DOCUMENT)
    try:
        yield registered
    finally:
        await bridge.execute_python(f"FreeCAD.closeDocument({DOCUMENT!r})")
        await bridge.disconnect()


async def sketch(tools: dict[str, Any]) -> str:
    """Create a sketch on the XY plane of the Body and return its name."""
    created = await tools["create_sketch"](body_name="Body", doc_name=DOCUMENT)
    return str(created["name"])


async def block(tools: dict[str, Any]) -> str:
    """Create a block of 30 x 30 x 35 mm and return the name of the pad."""
    name = await sketch(tools)
    await tools["add_sketch_rectangle"](sketch_name=name, **BLOCK)
    pad = await tools["pad_sketch"](sketch_name=name, length=35)
    assert pad["volume"] == pytest.approx(BLOCK_VOLUME)
    return str(pad["name"])


async def test_open_outline_is_rolled_back(
    tools: dict[str, Any], tmp_path: Path
) -> None:
    """A loose line breaks the pad: no pad is left, and nothing is exported."""
    name = await sketch(tools)
    await tools["add_sketch_rectangle"](sketch_name=name, **BLOCK)
    await tools["add_sketch_line"](sketch_name=name, x1=-2, y1=5, x2=-2, y2=15)
    with pytest.raises(ValueError, match="Wire is not closed"):
        await tools["pad_sketch"](sketch_name=name, length=35)
    names = [obj["name"] for obj in await tools["list_objects"](doc_name=DOCUMENT)]
    assert "Pad" not in names

    for tool, file in (("export_stl", "part.stl"), ("export_step", "part.step")):
        with pytest.raises(ValueError, match="no valid shape"):
            await tools[tool](file_path=str(tmp_path / file), object_names=["Body"])
        assert not (tmp_path / file).exists()

    # The Body can still be used
    await tools["delete_object"](object_name=name)
    await block(tools)


async def test_pocket_from_the_plane_of_the_pad_needs_reversed(
    tools: dict[str, Any],
) -> None:
    """A pocket goes against the normal of its sketch, away from the pad."""
    await block(tools)
    name = await sketch(tools)
    await tools["add_sketch_circle"](
        sketch_name=name, center_x=15, center_y=15, radius=3
    )
    pocket = {"sketch_name": name, "length": 35, "type": "ThroughAll"}
    with pytest.raises(ValueError, match="removed no material"):
        await tools["pocket_sketch"](**pocket)
    # The Body goes back to the pad, and the sketch is kept for the next attempt
    result = await tools["pocket_sketch"](**pocket, reversed=True)
    assert result["volume"] == pytest.approx(BLOCK_VOLUME - math.pi * 9 * 35, abs=0.01)


@pytest.mark.parametrize(
    ("tool", "size"), [("fillet_edges", "radius"), ("chamfer_edges", "size")]
)
async def test_all_edges_by_default(
    tools: dict[str, Any], tool: str, size: str
) -> None:
    """Without a list of edges, all of them are used."""
    result = await tools[tool](object_name=await block(tools), **{size: 1})
    assert 0 < result["volume"] < BLOCK_VOLUME


async def test_body_is_written_once(tools: dict[str, Any], tmp_path: Path) -> None:
    """The Body and its last feature are the same solid: 12 triangles, not 24."""
    await block(tools)
    path = tmp_path / "block.stl"
    result = await tools["export_stl"](file_path=str(path))
    assert result["objects"] == ["Body"]
    assert result["facet_count"] == 12
    assert path.stat().st_size == 84 + 50 * 12


async def test_empty_intersection_is_rolled_back(tools: dict[str, Any]) -> None:
    """Separate solids have nothing in common."""
    await tools["create_box"](name="Box")
    await tools["create_sphere"](name="Ball", radius=2)
    await tools["set_placement"](object_name="Ball", position=[100, 0, 0])
    with pytest.raises(ValueError, match="the result is empty"):
        await tools["boolean_operation"](
            operation="common", object1_name="Box", object2_name="Ball"
        )


SIZE = [30, 30, 35]
CASE = [
    {"action": "add", "shape": "box", "size": [30, 30, 35], "at": [[0, 0, 0]]},
    {"action": "cut", "shape": "box", "size": [26, 26, 33], "at": [[2, 2, 2]]},
]


async def test_build_part_measures_each_step(tools: dict[str, Any]) -> None:
    """Holes along the three axes, and several copies in one step."""
    holes = [
        {"action": "cut", "shape": "cylinder", "diameter": 4, "height": 2, **place}
        for place in (
            {"axis": "z", "at": [[15, 15, 0]]},
            {"axis": "x", "at": [[0, 15, 10], [28, 15, 10]]},
            {"axis": "y", "at": [[15, 0, 10], [15, 28, 10]]},
        )
    ]
    part = await tools["build_part"](
        name="Case", total_size=SIZE, steps=[*CASE, *holes]
    )
    hole = -math.pi * 4 * 2
    changes = [step["volume_change"] for step in part["steps"]]
    expected = [31500, -26 * 26 * 33, hole, 2 * hole, 2 * hole]
    assert changes == pytest.approx(expected, abs=0.01)
    assert (part["name"], part["size"], part["solids"]) == ("Case", [30, 30, 35], 1)
    assert "warning" not in part


async def test_build_part_error_keeps_the_document(tools: dict[str, Any]) -> None:
    """A wrong position leaves nothing, and a failed redraw keeps the part."""

    async def names() -> list[str]:
        return [obj["name"] for obj in await tools["list_objects"](doc_name=DOCUMENT)]

    wrong = [CASE[0], {**CASE[1], "at": [[100, 0, 0]]}]
    before = await names()
    with pytest.raises(ValueError, match=r"Step 2: the box .* is outside the part"):
        await tools["build_part"](name="Case", total_size=SIZE, steps=wrong)
    assert await names() == before

    await tools["build_part"](name="Case", total_size=SIZE, steps=CASE)
    drawn = await names()
    with pytest.raises(ValueError, match="already exists"):
        await tools["build_part"](name="Case", total_size=SIZE, steps=CASE)
    with pytest.raises(ValueError, match="outside the part"):
        await tools["build_part"](
            name="Case", total_size=SIZE, steps=wrong, replace=True
        )
    assert await names() == drawn


async def test_build_part_replaces_the_whole_part(tools: dict[str, Any]) -> None:
    """The solids of the previous part do not stay behind."""
    await tools["build_part"](name="Case", total_size=SIZE, steps=CASE)
    part = await tools["build_part"](
        name="Case", total_size=SIZE, steps=CASE[:1], replace=True
    )
    assert part["volume"] == pytest.approx(31500)
    objects = await tools["list_objects"](doc_name=DOCUMENT)
    assert [o["name"] for o in objects if o["type_id"].startswith("Part::")] == ["Case"]


async def test_build_part_does_not_replace_other_objects(
    tools: dict[str, Any],
) -> None:
    """`replace` is only for parts made with this tool."""
    await tools["create_box"](name="Mine")
    with pytest.raises(ValueError, match="was not made with build_part"):
        await tools["build_part"](
            name="Mine", total_size=SIZE, steps=CASE, replace=True
        )


async def test_build_part_warns_of_loose_pieces(tools: dict[str, Any]) -> None:
    """Two solids that do not touch are usually a wrong position."""
    apart = {"action": "add", "shape": "box", "size": [5, 5, 5], "at": [[50, 0, 0]]}
    part = await tools["build_part"](
        name="Case", total_size=[55, 30, 35], steps=[CASE[0], apart]
    )
    assert part["solids"] == 2
    assert "2 loose pieces" in part["warning"]


@pytest.mark.parametrize(("axis", "length"), [("x", 30), ("y", 30), ("z", 35)])
async def test_build_part_hole_through_the_part(
    tools: dict[str, Any], axis: str, length: float
) -> None:
    """`through` ignores where the cylinder starts."""
    hole = {"action": "cut", "shape": "cylinder", "diameter": 4, "axis": axis}
    steps = [CASE[0], {**hole, "through": True, "at": [[15, 15, 17]]}]
    part = await tools["build_part"](name="Case", total_size=SIZE, steps=steps)
    removed = part["steps"][1]["volume_change"]
    assert removed == pytest.approx(-math.pi * 4 * length, abs=0.01)
    assert "warning" not in part["steps"][1]


async def test_build_part_warns_of_shallow_holes(tools: dict[str, Any]) -> None:
    """Starting in the middle of the part makes half of the hole."""
    hole = {"action": "cut", "shape": "cylinder", "diameter": 4, "height": 35}
    steps = [CASE[0], {**hole, "at": [[15, 15, 17.5]]}]
    part = await tools["build_part"](name="Case", total_size=SIZE, steps=steps)
    assert "Only 50% of the cylinder" in part["steps"][1]["warning"]


async def test_build_part_checks_the_total_size(tools: dict[str, Any]) -> None:
    """A wall placed after the base, instead of on its end, makes the part longer."""
    base = {"action": "add", "shape": "box", "size": [50, 30, 4], "at": [[0, 0, 0]]}
    wall = {"action": "add", "shape": "box", "size": [4, 30, 40]}
    size = [50, 30, 40]
    message = r"measures \[54.*along X it goes from 0 \(step 1\) to 54 \(step 2\)\."
    with pytest.raises(ValueError, match=message):
        await tools["build_part"](
            name="Bracket", total_size=size, steps=[base, {**wall, "at": [[50, 0, 0]]}]
        )
    part = await tools["build_part"](
        name="Bracket", total_size=size, steps=[base, {**wall, "at": [[46, 0, 0]]}]
    )
    assert part["size"] == size
