"""Tool that builds a whole part from a list of solids.

Models that run locally make mistakes when a part takes dozens of calls, or a script
with the FreeCAD API. `build_part` takes the part as data, in one call. It runs no code
of the client, so a client can allow it without asking every time.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from pydantic import WithJsonSchema

from freecad_mcp.payloads import build_payload

_POINT = {
    "type": "array",
    "items": {"type": "number"},
    "minItems": 3,
    "maxItems": 3,
}
# More would be a model repeating itself: llama-server enforces the limits of the schema
MAX_STEPS = 40
MAX_COPIES = 50
# Written by hand: references to definitions confuse some clients and small models
STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["add", "cut"],
            "description": "add material, or cut it. The first step adds.",
        },
        "shape": {"type": "string", "enum": ["box", "cylinder"]},
        "size": {**_POINT, "description": "Only for box: size in X, Y and Z"},
        "diameter": {"type": "number", "description": "Only for cylinder"},
        "height": {
            "type": "number",
            "description": "Only for cylinder: its length. Not needed with through",
        },
        "through": {
            "type": "boolean",
            "description": (
                "Only to cut a cylinder: make the hole through the whole part along "
                "its axis, whatever its height and start"
            ),
        },
        "axis": {
            "type": "string",
            "enum": ["x", "y", "z"],
            "description": "Only for cylinder: direction it grows to. Default z.",
        },
        "at": {
            "type": "array",
            "items": _POINT,
            "minItems": 1,
            "maxItems": MAX_COPIES,
            "description": (
                "Positions [x, y, z], one for each copy of the solid. For a box, its "
                "minimum corner. For a cylinder, the center of its starting face."
            ),
        },
    },
    "required": ["action", "shape", "at"],
}
Steps = Annotated[
    list[dict[str, Any]],
    WithJsonSchema(
        {"type": "array", "items": STEP_SCHEMA, "minItems": 1, "maxItems": MAX_STEPS}
    ),
]
Size = Annotated[list[float], WithJsonSchema(_POINT)]


def _number(value: Any) -> bool:
    """Tell whether a value is a number; booleans do not count."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _point(value: Any) -> bool:
    """Tell whether a value is a list of three numbers."""
    return isinstance(value, list) and len(value) == 3 and all(map(_number, value))


def _measures(step: dict[str, Any], where: str) -> dict[str, Any]:
    """Return the shape of a step and its measures, checked."""
    shape = step.get("shape")
    if shape == "box":
        size = step.get("size")
        if not isinstance(size, list) or not _point(size) or min(size) <= 0:
            raise ValueError(f"{where}: a box needs size [x, y, z], all positive")
        return {"shape": shape, "size": size}
    if shape == "cylinder":
        through = step.get("through") is True and step.get("action") == "cut"
        measures: dict[str, Any] = {"shape": shape}
        if through:
            measures["through"] = True
        for key in ("diameter",) if through else ("diameter", "height"):
            value: Any = step.get(key)
            if not _number(value) or value <= 0:
                raise ValueError(f"{where}: a cylinder needs a positive {key}")
            measures[key] = value
        measures["axis"] = str(step.get("axis") or "z").lower()
        if measures["axis"] not in ("x", "y", "z"):
            raise ValueError(f"{where}: axis must be x, y or z")
        return measures
    raise ValueError(f"{where}: shape must be box or cylinder, not {shape!r}")


def normalize_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Check the steps of a part and fill in what can be left out.

    Args:
        steps: Steps as the client sent them.

    Returns:
        New steps, with only the keys that each shape needs.

    Raises:
        ValueError: If a step is wrong; the message says which one and why.
    """
    if not steps:
        raise ValueError("The part needs at least one step")
    normalized = []
    for number, step in enumerate(steps, 1):
        where = f"Step {number}"
        action, at = step.get("action"), step.get("at")
        if action not in ("add", "cut"):
            raise ValueError(f"{where}: action must be add or cut, not {action!r}")
        if number == 1 and action != "add":
            raise ValueError("Step 1 must add: there is nothing to cut yet")
        positions = [at] if _point(at) else at
        if not isinstance(positions, list) or not positions:
            raise ValueError(f"{where}: at must be a list of positions [x, y, z]")
        if not all(map(_point, positions)):
            raise ValueError(f"{where}: every position of at must be [x, y, z]")
        normalized.append({"action": action, "at": positions, **_measures(step, where)})
    return normalized


def register_part_tools(mcp: Any, get_bridge: Callable[[], Awaitable[Any]]) -> None:
    """Register the part building tool with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance.
        get_bridge: Async function to get the active bridge.
    """

    @mcp.tool()
    async def build_part(
        name: str,
        total_size: Size,
        steps: Steps,
        replace: bool = False,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Draw a complete part in one call, adding and cutting boxes and cylinders.

        The preferred way to draw boxes, enclosures, plates, brackets and knobs, with
        their holes, slots and hollows. The steps apply in order, in millimeters. The
        solids stay in the document and can be edited. If a step does nothing or
        fails, the error says which one, and the document does not change.

        Args:
            name: Name of the part, with letters, digits and underscores.
            total_size: Outer size [x, y, z] of the finished part, from the request.
                If the steps do not add up to it, the part is not created.
            steps: Solids to add and cut, in order.
            replace: Draw again a part made before with this name. To change a part or
                add something to it, send all its steps again with replace.
            doc_name: Document to draw in. Uses the active one if None, or creates one.

        Returns:
            Dictionary with the part:
                - name, document: Where the part is
                - steps: Volume that each step added or removed
                - volume, size, bounding_box: Measures to compare with the request
                - solids: Number of separate pieces; a part should have 1
                - warning: Only if there is something to review

        Example:
            An open box of 60 x 40 x 25 with walls and floor of 3, two holes of 4
            through the floor, one of 5 only through the wall of minimum X, and a slot
            10 wide and 8 high in the wall of maximum X, centered, up to the edge::

                build_part(name="Case", total_size=[60, 40, 25], steps=[
                    {"action": "add", "shape": "box", "size": [60, 40, 25],
                     "at": [[0, 0, 0]]},
                    {"action": "cut", "shape": "box", "size": [54, 34, 22],
                     "at": [[3, 3, 3]]},
                    {"action": "cut", "shape": "cylinder", "diameter": 4,
                     "axis": "z", "through": True, "at": [[10, 20, 0], [50, 20, 0]]},
                    {"action": "cut", "shape": "cylinder", "diameter": 5,
                     "height": 3, "axis": "x", "at": [[0, 20, 12]]},
                    {"action": "cut", "shape": "box", "size": [3, 10, 8],
                     "at": [[57, 15, 17]]},
                ])
        """
        if not name.isidentifier() or not name.isascii():
            raise ValueError(
                "name must have only letters without accents, digits and underscores, "
                f"and not start with a digit: {name!r}"
            )
        if not _point(total_size) or min(total_size) <= 0:
            raise ValueError("total_size must be [x, y, z], all positive")
        params = {
            "name": name,
            "total_size": total_size,
            "steps": normalize_steps(steps),
            "replace": replace,
            "doc_name": doc_name,
        }
        bridge = await get_bridge()
        result = await bridge.execute_python(build_payload("build_part", params))
        if result.success:
            return dict(result.result)
        # Only the reason: the traceback does not help to correct the steps
        reason = (result.error_traceback or "The part could not be built").strip()
        raise ValueError(reason.splitlines()[-1].removeprefix("ValueError: "))
