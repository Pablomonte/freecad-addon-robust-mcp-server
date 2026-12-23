"""Tests for the checks that stop tools from reporting a failed feature as done.

FreeCAD does not raise when it cannot compute a feature, so the code sent to it has to
look at the result. These tests run that code against stand-ins of FreeCAD objects.
"""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp.bridge.base import ExecutionResult
from freecad_mcp.tools.export import _build_mesh_code, _build_object_selection_code
from freecad_mcp.tools.objects import register_object_tools
from freecad_mcp.tools.partdesign import register_partdesign_tools
from freecad_mcp.tools.utils import FEATURE_CHECK_CODE

# Arguments of every tool that creates a solid feature
FEATURE_TOOLS: dict[str, dict[str, Any]] = {
    "pad_sketch": {"sketch_name": "Sketch", "length": 5},
    "pocket_sketch": {"sketch_name": "Sketch", "length": 5},
    "fillet_edges": {"object_name": "Pad", "radius": 1},
    "chamfer_edges": {"object_name": "Pad", "size": 1},
    "revolution_sketch": {"sketch_name": "Sketch"},
    "groove_sketch": {"sketch_name": "Sketch"},
    "create_hole": {"sketch_name": "Sketch"},
    "linear_pattern": {"feature_name": "Pad", "length": 10, "occurrences": 2},
    "polar_pattern": {"feature_name": "Pad", "occurrences": 3},
    "mirrored_feature": {"feature_name": "Pad"},
    "loft_sketches": {"sketch_names": ["Sketch", "Sketch001"]},
    "sweep_sketch": {"profile_sketch": "Sketch", "spine_sketch": "Sketch001"},
    "draft_feature": {"object_name": "Pad", "angle": 2},
    "thickness_feature": {
        "object_name": "Pad",
        "thickness": 1,
        "faces_to_remove": ["Face1"],
    },
    "subtractive_loft": {"sketch_names": ["Sketch", "Sketch001"]},
    "subtractive_pipe": {"profile_sketch": "Sketch", "spine_sketch": "Sketch001"},
    "boolean_operation": {
        "operation": "cut",
        "object1_name": "Box",
        "object2_name": "Cylinder",
    },
}
CUTTING_TOOLS = {
    "pocket_sketch",
    "groove_sketch",
    "create_hole",
    "subtractive_loft",
    "subtractive_pipe",
}


def make_shape(volume: float = 100.0, faces: int = 6, null: bool = False) -> Any:
    """Return a stand-in of a Part shape."""
    return SimpleNamespace(
        Volume=volume,
        Faces=[object()] * faces,
        Solids=[object()],
        BoundBox=SimpleNamespace(XMin=0, YMin=0, ZMin=0, XMax=10, YMax=5, ZMax=2),
        isNull=lambda: null,
    )


def make_object(
    name: str = "Pad",
    shape: Any = None,
    valid: bool = True,
    status: str = "Valid",
    undo_mode: int = 1,
    **properties: Any,
) -> Any:
    """Return a stand-in of a FreeCAD document object."""
    return SimpleNamespace(
        Name=name,
        Document=MagicMock(UndoMode=undo_mode),
        Shape=shape or make_shape(),
        isValid=lambda: valid,
        getStatusString=lambda: status,
        **properties,
    )


@pytest.fixture
def check() -> Any:
    """Return the `_check_feature` function that runs inside FreeCAD."""
    namespace: dict[str, Any] = {}
    exec(FEATURE_CHECK_CODE, namespace)  # noqa: S102 - code of the project
    return namespace["_check_feature"]


class TestCheckFeature:
    """Tests for `_check_feature`."""

    def test_good_feature_returns_its_measures(self, check: Any) -> None:
        """The measures let a client without images verify the part."""
        assert check(make_object()) == {
            "volume": 100.0,
            "solids": 1,
            "bounding_box": {"min": [0, 0, 0], "max": [10, 5, 2]},
        }

    def test_open_outline_explains_how_to_fix_the_sketch(self, check: Any) -> None:
        """The message of FreeCAD alone does not say what to do."""
        pad = make_object(
            shape=make_shape(null=True), valid=False, status="Wire is not closed."
        )
        with pytest.raises(ValueError, match=r"Wire is not closed\. Every outline"):
            check(pad)

    def test_broken_previous_feature_is_named(self, check: Any) -> None:
        """The cause is in the first broken feature, not in the new one."""
        null = make_shape(null=True)
        base = make_object("Pad", null, valid=False, status="Wire is not closed.")
        pocket = make_object("Pocket", null, status="Touched", BaseFeature=base)
        with pytest.raises(ValueError, match="previous feature 'Pad' is broken"):
            check(pocket)

    def test_valid_feature_without_faces_is_an_error(self, check: Any) -> None:
        """The common volume of separate solids is valid and empty."""
        with pytest.raises(ValueError, match="the result is empty"):
            check(make_object("Common", make_shape(volume=0, faces=0)))

    def test_cut_that_removes_nothing_is_an_error(self, check: Any) -> None:
        """A pocket going away from the solid is valid for FreeCAD."""
        pocket = make_object("Pocket", BaseFeature=make_object())
        with pytest.raises(ValueError, match=r"removed no material.*`reversed`"):
            check(pocket, cuts=True)

    @pytest.mark.parametrize("undo_mode", [0, 1])
    def test_failed_feature_is_removed_without_undo(
        self, check: Any, undo_mode: int
    ) -> None:
        """Undo is off in headless mode, so aborting the transaction does nothing."""
        body = MagicMock(TypeId="PartDesign::Body")
        pad = make_object(
            shape=make_shape(null=True),
            valid=False,
            undo_mode=undo_mode,
            getParentGeoFeatureGroup=lambda: body,
        )
        with pytest.raises(ValueError, match="Pad could not be computed"):
            check(pad)
        removed = undo_mode == 0
        assert body.removeObject.called is removed
        assert pad.Document.removeObject.called is removed

    def test_cut_that_removes_material_passes(self, check: Any) -> None:
        """A normal pocket is accepted."""
        pocket = make_object("Pocket", make_shape(80), BaseFeature=make_object())
        assert check(pocket, cuts=True)["volume"] == 80


class TestToolsUseTheCheck:
    """Every tool that creates a solid checks it before ending the transaction."""

    @pytest.fixture
    def bridge(self) -> AsyncMock:
        """Return a bridge that accepts any code."""
        bridge = AsyncMock()
        bridge.execute_python.return_value = ExecutionResult(
            success=True, result={}, stdout="", stderr="", execution_time_ms=1
        )
        return bridge

    @pytest.fixture
    def tools(self, bridge: AsyncMock) -> dict[str, Any]:
        """Return the modeling tools by name."""
        registered: dict[str, Any] = {}
        mcp = MagicMock()
        mcp.tool = lambda: lambda f: registered.setdefault(f.__name__, f)

        async def get_bridge() -> AsyncMock:
            return bridge

        register_partdesign_tools(mcp, get_bridge)
        register_object_tools(mcp, get_bridge)
        return registered

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", FEATURE_TOOLS)
    async def test_checked_before_commit(
        self, tools: dict[str, Any], bridge: AsyncMock, name: str
    ) -> None:
        """A failure found after the commit could not be rolled back."""
        await tools[name](**FEATURE_TOOLS[name])
        code = bridge.execute_python.call_args.args[0]
        compile(code, name, "exec")
        steps = code[code.rindex("doc.recompute()") :].splitlines()[:3]
        assert "_measures = _check_feature(" in steps[1]
        assert ("cuts=True" in steps[1]) is (name in CUTTING_TOOLS)
        assert steps[2].strip() == "doc.commitTransaction()"
        assert "**_measures" in code

    @pytest.mark.asyncio
    async def test_pocket_can_be_reversed(
        self, tools: dict[str, Any], bridge: AsyncMock
    ) -> None:
        """From a base plane, only a reversed pocket reaches the pad."""
        await tools["pocket_sketch"](sketch_name="Sketch", length=5, reversed=True)
        assert "pocket.Reversed = True" in bridge.execute_python.call_args.args[0]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", ["fillet_edges", "chamfer_edges"])
    async def test_all_edges_are_passed_by_name(
        self, tools: dict[str, Any], bridge: AsyncMock, name: str
    ) -> None:
        """PartDesign takes the names of the edges, not the edges."""
        await tools[name](**FEATURE_TOOLS[name])
        code = bridge.execute_python.call_args.args[0]
        assert 'f"Edge{i+1}"' in code


class TestExportSelection:
    """Tests for the selection of objects to export."""

    @staticmethod
    def select(
        objects: list[Any], names: list[str] | None = None, gui: bool = True, **kw: Any
    ) -> list[str]:
        """Run the selection code and return the names of the objects chosen."""
        by_name = {obj.Name: obj for obj in objects}
        namespace: dict[str, Any] = {
            "FreeCAD": SimpleNamespace(GuiUp=gui),
            "doc": SimpleNamespace(Objects=objects, getObject=by_name.get),
        }
        code = _build_object_selection_code(names, **kw)
        exec(code, namespace)  # noqa: S102 - code of the project
        return [obj.Name for obj in namespace["objects"]]

    @staticmethod
    def part(name: str, type_id: str = "Part::Box", visible: bool = True, **kw: Any):
        """Return a stand-in of an object of the tree."""
        view = SimpleNamespace(Visibility=visible)
        return make_object(name, TypeId=type_id, ViewObject=view, **kw)

    def test_body_is_exported_once(self) -> None:
        """The Body and its last feature are the same solid."""
        pad = self.part("Pad", "PartDesign::Pad")
        plane = self.part("XY_Plane", "App::Plane")
        body = self.part("Body", "PartDesign::Body", Group=[pad])
        assert self.select([body, plane, pad]) == ["Body"]

    def test_hidden_objects_count_only_without_interface(self) -> None:
        """There is no visibility in headless mode."""
        objects = [self.part("Box"), self.part("Tool", visible=False)]
        assert self.select(objects) == ["Box"]
        assert self.select(objects, gui=False) == ["Box", "Tool"]

    def test_broken_body_is_an_error(self) -> None:
        """FreeCAD would write an empty file."""
        body = self.part(
            "Body",
            "PartDesign::Body",
            Group=[],
            shape=make_shape(null=True),
            status="Touched",
        )
        with pytest.raises(ValueError, match=r"no valid shape: \['Body \(Touched\)'\]"):
            self.select([body])

    def test_missing_names_are_an_error(self) -> None:
        """Leaving them out would export an incomplete part."""
        with pytest.raises(ValueError, match=r"not found: \['Lid'\].*\['Box'\]"):
            self.select([self.part("Box")], ["Box", "Lid"])

    def test_sketches_are_left_out_of_meshes(self) -> None:
        """A mesh only stores surfaces; STEP also stores curves."""
        sketch = self.part(
            "Sketch", "Sketcher::SketchObject", shape=make_shape(0, faces=0)
        )
        objects = [self.part("Box"), sketch]
        assert self.select(objects, needs_faces=True) == ["Box"]
        assert self.select(objects) == ["Box", "Sketch"]

    def test_empty_mesh_is_not_written(self) -> None:
        """An STL without triangles is a valid file of 84 bytes."""
        code = _build_mesh_code(None, 0.1, "/tmp/part.stl")
        compile(code, "mesh", "exec")
        assert code.index("CountFacets == 0") < code.index("final_mesh.write(")
