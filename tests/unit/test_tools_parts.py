"""Tests for the tool that builds a whole part from a list of solids."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp.bridge.base import ExecutionResult
from freecad_mcp.tools.parts import (
    MAX_COPIES,
    MAX_STEPS,
    normalize_steps,
    register_part_tools,
)

BOX = {"action": "add", "shape": "box", "size": [30, 30, 35], "at": [[0, 0, 0]]}
SIZE = [30, 30, 35]
HOLE = {
    "action": "cut",
    "shape": "cylinder",
    "diameter": 3,
    "height": 2,
    "at": [5, 5, 0],
}


class TestNormalizeSteps:
    """Tests for the check of the steps."""

    def test_fills_in_what_can_be_left_out(self) -> None:
        """Small models send a single position without the outer list."""
        assert normalize_steps([BOX, HOLE]) == [
            BOX,
            {**HOLE, "at": [[5, 5, 0]], "axis": "z"},
        ]

    def test_drops_keys_of_other_shapes(self) -> None:
        """A box with a diameter is still a box."""
        assert normalize_steps([{**BOX, "diameter": 0, "axis": "z"}]) == [BOX]

    def test_hole_through_the_part_needs_no_height(self) -> None:
        """The payload takes the height and the start from the part."""
        through = {k: v for k, v in HOLE.items() if k != "height"} | {"through": True}
        cut = normalize_steps([BOX, through])[1]
        assert cut["through"] is True
        assert "height" not in cut
        # It has no meaning to add material
        with pytest.raises(ValueError, match="positive height"):
            normalize_steps([{**through, "action": "add"}])

    @pytest.mark.parametrize(
        ("steps", "message"),
        [
            ([], "at least one step"),
            ([HOLE], "Step 1 must add"),
            ([BOX, {**HOLE, "action": "drill"}], "Step 2: action must be"),
            ([{**BOX, "shape": "sphere"}], "shape must be box or cylinder"),
            ([{**BOX, "size": [30, 30]}], "needs size"),
            ([{**BOX, "size": [30, 0, 35]}], "all positive"),
            ([BOX, {**HOLE, "diameter": None}], "positive diameter"),
            ([BOX, {**HOLE, "height": True}], "positive height"),
            ([BOX, {**HOLE, "axis": "w"}], "axis must be"),
            ([{**BOX, "at": []}], "list of positions"),
            ([{**BOX, "at": [[0, 0]]}], "every position"),
        ],
    )
    def test_says_which_step_is_wrong(
        self, steps: list[dict[str, Any]], message: str
    ) -> None:
        """The message has to be enough to correct the call."""
        with pytest.raises(ValueError, match=message):
            normalize_steps(steps)


class TestBuildPart:
    """Tests for the tool."""

    @pytest.fixture
    def bridge(self) -> AsyncMock:
        """Return a bridge that accepts any code."""
        bridge = AsyncMock()
        bridge.execute_python.return_value = ExecutionResult(
            success=True,
            result={"name": "Case", "volume": 31500.0},
            stdout="",
            stderr="",
            execution_time_ms=1,
        )
        return bridge

    @pytest.fixture
    def build_part(self, bridge: AsyncMock) -> Any:
        """Return the registered tool."""
        registered: dict[str, Any] = {}
        mcp = MagicMock()
        mcp.tool = lambda: lambda f: registered.setdefault(f.__name__, f)

        async def get_bridge() -> AsyncMock:
            return bridge

        register_part_tools(mcp, get_bridge)
        return registered["build_part"]

    async def test_sends_the_steps_as_data(
        self, build_part: Any, bridge: AsyncMock
    ) -> None:
        """Nothing that the client sends becomes code."""
        result = await build_part(
            name="Case", total_size=SIZE, steps=[BOX, HOLE], replace=True
        )
        assert result == {"name": "Case", "volume": 31500.0}
        code = bridge.execute_python.call_args.args[0]
        compile(code, "build_part", "exec")
        call = code.splitlines()[-1]
        literal = call.removeprefix("_result_ = main(_json.loads(").removesuffix("))")
        params = json.loads(eval(literal, {"__builtins__": {}}))  # noqa: S307
        assert params == {
            "name": "Case",
            "total_size": SIZE,
            "steps": normalize_steps([BOX, HOLE]),
            "replace": True,
            "doc_name": None,
        }

    @pytest.mark.parametrize("name", ["", "Mi caja", "1Case", "Cajón"])
    async def test_rejects_names_that_freecad_would_change(
        self, build_part: Any, bridge: AsyncMock, name: str
    ) -> None:
        """With another name, the part would not be found when exporting it."""
        with pytest.raises(ValueError, match="name must have only"):
            await build_part(name=name, total_size=SIZE, steps=[BOX])
        bridge.execute_python.assert_not_called()

    @pytest.mark.parametrize("size", [[30, 30], [30, 30, 0], None])
    async def test_rejects_a_wrong_total_size(
        self, build_part: Any, bridge: AsyncMock, size: Any
    ) -> None:
        """The size is what the part is checked against."""
        with pytest.raises(ValueError, match="total_size must be"):
            await build_part(name="Case", total_size=size, steps=[BOX])
        bridge.execute_python.assert_not_called()

    async def test_error_has_only_the_reason(
        self, build_part: Any, bridge: AsyncMock
    ) -> None:
        """The traceback of the payload is noise for the model."""
        bridge.execute_python.return_value = ExecutionResult(
            success=False,
            result=None,
            stdout="",
            stderr="",
            execution_time_ms=1,
            error_type="ValueError",
            error_traceback="Traceback:\n  File x\nValueError: Step 2: outside\n",
        )
        with pytest.raises(ValueError, match=r"^Step 2: outside$"):
            await build_part(name="Case", total_size=SIZE, steps=[BOX])


def test_schema_has_no_references() -> None:
    """Clients and grammars of local models handle inline schemas better."""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(name="test")
    register_part_tools(server, AsyncMock())
    tool = server._tool_manager.list_tools()[0]
    schema = json.dumps(tool.parameters)
    assert "$ref" not in schema
    assert '"enum": ["box", "cylinder"]' in schema
    # Limits stop a model that repeats itself from filling its context
    assert f'"maxItems": {MAX_STEPS}' in schema
    assert f'"maxItems": {MAX_COPIES}' in schema
