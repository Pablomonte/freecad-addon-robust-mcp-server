"""Integration tests for parts that FreeCAD cannot compute.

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
