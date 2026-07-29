"""Project enclosure tools for FreeCAD Robust MCP Server.

This module provides composite tools for creating practical 3D-printable
enclosures (e.g. for electronics projects). The workflow builds a hollow box
with a separate lid from simple Part primitives, so it is safe and works in
both GUI and headless modes.
"""

from collections.abc import Awaitable, Callable
from typing import Any


def register_enclosure_tools(
    mcp: Any, get_bridge: Callable[[], Awaitable[Any]]
) -> None:
    """Register enclosure-related composite tools.

    Args:
        mcp: The FastMCP/Robust MCP Server instance.
        get_bridge: Async function returning the active bridge connection.
    """

    @mcp.tool()
    async def create_project_enclosure(
        inner_width: float,
        inner_height: float,
        inner_depth: float,
        wall_thickness: float = 2.0,
        lid_thickness: float | None = None,
        include_lid: bool = True,
        name: str = "Enclosure",
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Create a hollow 3D-printable enclosure with a separate lid.

        The enclosure is generated as a solid shell with the requested inner
        dimensions. A flat lid is placed on top of the shell. All dimensions
        are in millimetres.

        Args:
            inner_width: Inner width of the usable cavity.
            inner_height: Inner height of the usable cavity.
            inner_depth: Inner depth of the usable cavity.
            wall_thickness: Thickness of the walls and floor (default 2.0).
            lid_thickness: Thickness of the lid. Defaults to wall_thickness.
            include_lid: Whether to create a separate lid object.
            name: Base name for the created objects.
            doc_name: Target document. Uses active document if None.

        Returns:
            Dictionary containing:
                - enclosure: Name of the hollow shell object
                - lid: Name of the lid object (None if include_lid is False)
                - outer_width: Outer width
                - outer_height: Outer height
                - outer_depth: Outer depth of the shell
                - volume: Enclosure shell volume
                - valid: True if the resulting geometry is valid
        """
        bridge = await get_bridge()

        lid_thickness = lid_thickness or wall_thickness

        code = f"""
import FreeCAD
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    doc = FreeCAD.newDocument("Unnamed")

inner_width = {inner_width!r}
inner_height = {inner_height!r}
inner_depth = {inner_depth!r}
wall = {wall_thickness!r}
lid_thick = {lid_thickness!r}
include_lid = {include_lid!r}
base_name = {name!r}

# Outer dimensions of the shell
outer_width = inner_width + 2 * wall
outer_height = inner_height + 2 * wall
outer_depth = inner_depth + wall

# Outer solid box
outer = Part.makeBox(outer_width, outer_height, outer_depth)

# Inner cavity, offset by wall thickness on all sides (and floor)
inner = Part.makeBox(
    inner_width,
    inner_height,
    inner_depth,
    FreeCAD.Vector(wall, wall, wall),
)

shell = outer.cut(inner)

# Wrap in transaction for undo support
doc.openTransaction("Create project enclosure")
try:
    enclosure = doc.addObject("Part::Feature", base_name)
    enclosure.Shape = shell

    lid_name = None
    if include_lid:
        lid = Part.makeBox(outer_width, outer_height, lid_thick, FreeCAD.Vector(0, 0, outer_depth))
        lid_obj = doc.addObject("Part::Feature", base_name + "_Lid")
        lid_obj.Shape = lid
        lid_name = lid_obj.Name

    doc.recompute()
    doc.commitTransaction()

    _result_ = {{
        "enclosure": enclosure.Name,
        "lid": lid_name,
        "outer_width": outer_width,
        "outer_height": outer_height,
        "outer_depth": outer_depth,
        "volume": enclosure.Shape.Volume,
        "valid": enclosure.Shape.isValid(),
    }}
except Exception:
    doc.abortTransaction()
    raise
"""
        result = await bridge.execute_python(code)
        if result.success and result.result:
            return result.result
        raise ValueError(
            f"Failed to create project enclosure: "
            f"{result.error_traceback or result.stderr or 'unknown error'}"
        )
