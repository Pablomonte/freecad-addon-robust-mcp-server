"""Tests for structural analysis, without FreeCAD, Gmsh nor CalculiX."""

import math
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp.bridge.base import ExecutionResult
from freecad_mcp.fem import process
from freecad_mcp.fem.materials import MATERIALS, Material, get_material
from freecad_mcp.fem.mesh import default_element_size, mesh_brep, read_msh
from freecad_mcp.fem.process import FemError, find_program, run_program
from freecad_mcp.fem.solver import (
    StaticResult,
    read_frd,
    read_frequencies,
    solve_modal,
    solve_static,
    stress_across,
    von_mises,
)
from freecad_mcp.tools import analysis

# A tetrahedron with legs of 2 mm and its middle nodes, in the order of Gmsh.
# Face1 lies on Z = 0 and Face2 on X = 0.
MSH = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
10
1 0 0 0
2 2 0 0
3 0 2 0
4 0 0 2
5 1 0 0
6 1 1 0
7 0 1 0
8 0 0 1
9 0 1 1
10 1 0 1
$EndNodes
$Elements
4
1 15 2 0 1 1
2 9 2 0 1 1 2 3 5 6 7
3 9 2 0 2 1 3 4 7 9 8
4 11 2 0 1 1 2 3 4 5 6 7 8 9 10
$EndElements
"""

DAT = """
     E I G E N V A L U E   O U T P U T

 MODE NO    EIGENVALUE                       FREQUENCY
                                     REAL PART            IMAGINARY PART
                           (RAD/TIME)      (CYCLES/TIME     (RAD/TIME)

      1   0.3730474E+06   0.6107761E+03   0.9720803E+02   0.0000000E+00
      2   0.2258722E+07   0.1502904E+04   0.2391947E+03   0.0000000E+00

     P A R T I C I P A T I O N   F A C T O R S

      1   0.2026105E-08   0.8366382E-08   0.4262612E-02   0.8965425E-07
"""

TOTALS = """
 total force (fx,fy,fz) for set NFIX and time  0.1000000E+01

        0.000000E+00  0.000000E+00  {:E}
"""


def frd_block(field, rows):
    """Return a block of results, whose columns may touch each other."""
    lines = [f" -4  {field}        4    1", " -5  D1          1    2    1    0"]
    for node, values in rows.items():
        lines.append(f" -1{node:10d}" + "".join(f"{v:12.5E}" for v in values))
    return "\n".join([*lines, " -3", ""])


@pytest.fixture
def mesh(tmp_path):
    """Return the mesh of one tetrahedron."""
    path = tmp_path / "one.msh"
    path.write_text(MSH)
    return read_msh(path)


class TestMaterials:
    def test_replaces_properties(self):
        pla = get_material("pla", {"yield_strength_mpa": 30})
        assert (pla.yield_strength_mpa, pla.density_kg_m3) == (30, 1240)
        assert MATERIALS["PLA"].yield_strength_mpa == 50

    def test_mass(self):
        assert get_material("PLA").mass_g(1000) == pytest.approx(1.24)

    def test_own_material(self):
        values = {
            "density_kg_m3": 1,
            "youngs_modulus_mpa": 2,
            "poisson_ratio": 0.3,
            "yield_strength_mpa": 4,
        }
        assert get_material("wood", values) == Material("wood", 1, 2, 0.3, 4)

    @pytest.mark.parametrize(
        ("name", "values", "reason"),
        [
            ("wood", None, "Unknown material"),
            ("PLA", {"stiffness": 1}, "Unknown properties"),
            ("PLA", {"density_kg_m3": 0}, "must be positive"),
            ("PLA", {"poisson_ratio": 0.5}, r"less than 0\.5"),
            ("PLA", {"layer_strength_factor": 1.2}, "more than 1"),
        ],
    )
    def test_rejects(self, name, values, reason):
        with pytest.raises(ValueError, match=reason):
            get_material(name, values)


class TestMesh:
    def test_reads_faces_and_reorders_nodes(self, mesh):
        assert set(mesh.faces) == {1, 2}
        assert mesh.tets == [(1, 2, 3, 4, 5, 6, 7, 8, 10, 9)]
        assert mesh.face_nodes([1]) == {1, 2, 3, 5, 6, 7}

    def test_measures_faces(self, mesh):
        area, center = mesh.face_measures(1)
        assert area == pytest.approx(2)
        assert center == pytest.approx((2 / 3, 2 / 3, 0))

    def test_force_goes_to_the_middle_nodes(self, mesh):
        forces = mesh.force_on_faces([1], (0, 0, -9))
        assert forces[1] == pytest.approx((0, 0, 0))
        assert forces[5] == pytest.approx((0, 0, -3))
        assert sum(f[2] for f in forces.values()) == pytest.approx(-9)

    @pytest.mark.parametrize("pressure", [3, -3])
    def test_pressure_pushes_into_the_material(self, mesh, pressure):
        for face, axis in ((1, 2), (2, 0)):
            forces = mesh.pressure_on_faces([face], pressure)
            total = [sum(f[i] for f in forces.values()) for i in range(3)]
            expected = [0.0, 0.0, 0.0]
            expected[axis] = 2 * pressure
            assert total == pytest.approx(expected)

    def test_weight_on_nodes_adds_up_to_the_volume(self, mesh):
        assert mesh.volume_at(set(mesh.nodes)) == pytest.approx(8 / 6)
        assert mesh.volume_at({1}) == pytest.approx(-8 / 6 / 20)

    def test_default_size_has_limits(self):
        assert default_element_size(100, 100, 60) == 1
        assert default_element_size(1, 1000, 80) == 1
        assert default_element_size(1000, 1, 80) == 4

    def test_mesh_brep(self, monkeypatch, tmp_path):
        def fake(command, folder, timeout_s):
            assert (command[0], timeout_s) == ("gmsh", 9)
            assert "MeshSizeMax = 2;" in (folder / "shape.geo").read_text()
            (folder / "shape.msh").write_text(MSH)

        monkeypatch.setattr("freecad_mcp.fem.mesh.run_program", fake)
        assert len(mesh_brep("text", 2, tmp_path, "gmsh", 9).tets) == 1
        assert (tmp_path / "shape.brep").read_text() == "text"
        monkeypatch.setattr("freecad_mcp.fem.mesh.MAX_NODES", 5)
        with pytest.raises(FemError, match="10 nodes and the limit is 5"):
            mesh_brep("text", 2, tmp_path, "gmsh", 9)

    def test_mesh_without_solids(self, monkeypatch, tmp_path):
        (tmp_path / "shape.msh").write_text("$Nodes\n0\n$EndNodes\n")
        monkeypatch.setattr("freecad_mcp.fem.mesh.run_program", MagicMock())
        with pytest.raises(FemError, match="no solid elements"):
            mesh_brep("text", 2, tmp_path, "gmsh")


class TestProcess:
    def test_missing_program_says_how_to_install_it(self, monkeypatch):
        monkeypatch.setattr(process.shutil, "which", lambda _: None)
        with pytest.raises(FemError, match="FREECAD_CCX_PATH"):
            find_program("ccx")

    def test_configured_path(self):
        assert find_program("gmsh", Path(sys.executable)) == sys.executable

    @pytest.mark.parametrize(
        ("code", "reason"),
        [
            ("print(' *ERROR in e_c3d: bad element')", "bad element"),
            ("import sys; print('gone'); sys.exit(3)", r"code 3\):\ngone"),
            ("import time; time.sleep(30)", "did not finish"),
        ],
    )
    def test_failures(self, tmp_path, code, reason):
        with pytest.raises(FemError, match=reason):
            run_program([sys.executable, "-c", code], tmp_path, 2)

    def test_harmless_mention_of_errors(self, tmp_path):
        code = "print('Info: 0 errors')"
        assert "0 errors" in run_program([sys.executable, "-c", code], tmp_path, 20)


class TestSolver:
    def test_stress_measures(self):
        assert von_mises((5, 0, 0, 0, 0, 0)) == pytest.approx(5)
        assert von_mises((4, 4, 4, 0, 0, 0)) == 0
        assert von_mises((0, 0, 0, 1, 0, 0)) == pytest.approx(math.sqrt(3))
        assert stress_across((1, 2, -3, 0, 0, 0), (0, 0, 9)) == pytest.approx(-3)
        assert stress_across((0, 0, 0, 2, 0, 0), (1, 1, 0)) == pytest.approx(2)

    def test_frd_columns_without_spaces(self, tmp_path):
        path = tmp_path / "a.frd"
        rows = {7: (-1.5, -2.5e-10, -3), 123456: (1, 2, 3)}
        path.write_text(frd_block("OTHER", {1: (9,)}) + frd_block("DISP", rows))
        assert read_frd(path, "DISP") == [rows]

    def test_static(self, mesh, monkeypatch, tmp_path):
        def fake(command, folder, timeout_s):  # noqa: ARG001
            assert command == ["ccx", "static"]
            rows = dict.fromkeys(mesh.nodes, (0, 0, -1))
            stress = dict.fromkeys(mesh.nodes, (1, 0, 0, 0, 0, 0))
            text = frd_block("DISP", rows) + frd_block("STRESS", stress)
            (folder / "static.frd").write_text(text)
            (folder / "static.dat").write_text(TOTALS.format(3))

        monkeypatch.setattr("freecad_mcp.fem.solver.run_program", fake)
        fixed = mesh.face_nodes([1])
        result = solve_static(
            mesh,
            get_material("PLA"),
            fixed,
            {5: (0, 0, -2), 4: (0, 1, 0)},
            tmp_path,
            "ccx",
            acceleration=(0, 0, -10),
        )
        # The force on node 5 goes straight to the support, and so does the
        # weight that falls on its nodes
        weight = mesh.volume_at(fixed) * 1240e-9 * 10
        assert result.reaction == pytest.approx((0, 0, 5 + weight))
        lines = (tmp_path / "static.inp").read_text().splitlines()
        assert "5,3,-2" in lines
        assert "4,2,1" in lines
        assert "EALL,GRAV,10000,0,0,-1" in lines
        assert "1.24e-09" in lines

    def test_static_without_results(self, mesh, monkeypatch, tmp_path):
        monkeypatch.setattr("freecad_mcp.fem.solver.run_program", MagicMock())
        (tmp_path / "static.frd").write_text("")
        (tmp_path / "static.dat").write_text("")
        with pytest.raises(FemError, match="without results"):
            solve_static(mesh, get_material("PLA"), {1}, {}, tmp_path, "ccx")

    def test_static_not_finite(self, mesh, monkeypatch, tmp_path):
        monkeypatch.setattr("freecad_mcp.fem.solver.run_program", MagicMock())
        text = frd_block("DISP", {1: (math.nan, 0, 0)})
        text += frd_block("STRESS", {1: (0,) * 6})
        (tmp_path / "static.frd").write_text(text)
        (tmp_path / "static.dat").write_text(TOTALS.format(0))
        with pytest.raises(FemError, match="not finite"):
            solve_static(mesh, get_material("PLA"), {1}, {}, tmp_path, "ccx")

    def test_modal(self, mesh, monkeypatch, tmp_path):
        monkeypatch.setattr("freecad_mcp.fem.solver.run_program", MagicMock())
        (tmp_path / "modal.dat").write_text(DAT)
        shapes = [{1: (0, 0, 2)}, {1: (1, 1, 0)}]
        (tmp_path / "modal.frd").write_text(
            "".join(frd_block("DISP", s) for s in shapes)
        )
        assert read_frequencies(tmp_path / "modal.dat") == [97.20803, 239.1947]
        args = (mesh, get_material("PLA"), {1})
        modes = solve_modal(*args, 2, tmp_path, "ccx")
        assert [m.share for m in modes] == [(0, 0, 1), (0.5, 0.5, 0)]
        with pytest.raises(FemError, match="2 of 3 modes"):
            solve_modal(*args, 3, tmp_path, "ccx")


class TestSummary:
    def summary(self, mesh, stress, direction=None, material="PLA", distance=0.5):
        result = StaticResult(
            {1: (0, 0, 0), 4: (0, 3, 4)}, {4: stress, 1: (1, 0, 0, 0, 0, 0)}, (0, 0, 0)
        )
        return analysis.summarize_static(
            mesh, result, get_material(material), {1}, direction, distance
        )

    def test_unknown_print_direction_uses_the_weak_one(self, mesh):
        found = self.summary(mesh, (10, 0, 0, 0, 0, 0))
        assert found["safety_factor"] == pytest.approx(3.5)
        assert "every direction" in found["safety_factor_basis"]
        assert found["max_displacement_mm"] == 5
        assert found["max_von_mises_at"] == [0, 0, 2]

    def test_layers_pulled_apart(self, mesh):
        found = self.summary(mesh, (10, 0, 0, 0, 0, 0), (1, 0, 0))
        assert found["safety_factor"] == pytest.approx(3.5)
        assert found["safety_factor_basis"] == "tension between layers"

    def test_layers_along_the_load(self, mesh):
        found = self.summary(mesh, (10, 0, 0, 0, 0, 0), (0, 0, 1))
        assert found["safety_factor"] == pytest.approx(5)
        assert found["max_layer_tension_mpa"] == 0

    def test_metal_has_no_layers(self, mesh):
        found = self.summary(mesh, (10, 0, 0, 0, 0, 0), material="STEEL_S235")
        assert found["safety_factor"] == pytest.approx(23.5)

    def test_support_stress_is_told_apart(self, mesh):
        found = self.summary(mesh, (10, 0, 0, 0, 0, 0))
        assert not found["max_at_support"]
        assert found["max_von_mises_away_from_supports_mpa"] == 10
        found = self.summary(mesh, (0.5, 0, 0, 0, 0, 0))
        assert found["max_at_support"]
        assert found["max_von_mises_away_from_supports_mpa"] == 0.5
        found = self.summary(mesh, (10, 0, 0, 0, 0, 0), distance=5)
        assert found["max_von_mises_away_from_supports_mpa"] is None


MODEL = {
    "volume_mm3": 8 / 6,
    "area_mm2": 10.0,
    "diagonal_mm": 3.5,
    "brep": "text",
    "faces": [
        {"face": "Face1", "area_mm2": 2.0, "center": [2 / 3, 2 / 3, 0]},
        {"face": "Face2", "area_mm2": 2.0, "center": [0, 2 / 3, 2 / 3]},
        {"face": "Face3", "area_mm2": 9.0, "center": [0, 0, 0]},
    ],
}


class TestTools:
    @pytest.fixture
    def tools(self, monkeypatch, tmp_path, mesh):
        """Return the tools with a double of FreeCAD and of both programs."""
        monkeypatch.setenv("FREECAD_WORKSPACE_ROOT", str(tmp_path))
        monkeypatch.setattr(analysis, "find_program", lambda name, _: name)
        monkeypatch.setattr(analysis, "mesh_brep", lambda *_: mesh)
        bridge = AsyncMock()
        bridge.execute_python.return_value = ExecutionResult(
            success=True, result=MODEL, stdout="", stderr="", execution_time_ms=1
        )
        registered: dict[str, Any] = {}
        mcp = MagicMock()
        mcp.tool = lambda: lambda f: registered.setdefault(f.__name__, f)
        analysis.register_analysis_tools(mcp, AsyncMock(return_value=bridge))
        return registered

    def solve_with(self, monkeypatch, stress, reaction, moved=0.1):
        result = StaticResult(
            {4: (moved, 0, 0)}, {4: (stress, 0, 0, 0, 0, 0)}, reaction
        )
        monkeypatch.setattr(analysis, "solve_static", lambda *_: result)

    async def test_list_faces(self, tools):
        assert len((await tools["list_faces"]("part"))["faces"]) == 3

    async def test_static(self, tools, monkeypatch, tmp_path):
        self.solve_with(monkeypatch, 10, (-6, 0, 0))
        report = await tools["run_static_analysis"](
            "part",
            ["Face1"],
            [
                {"faces": ["Face2"], "force": [4, 0, 0]},
                {"faces": ["Face2"], "pressure_mpa": 1},
            ],
            output_dir=str(tmp_path / "new"),
        )
        assert report["applied_force_n"] == [6, 0, 0]
        assert report["safety_factor"] == pytest.approx(3.5)
        assert report["warnings"] == []
        assert report["output_dir"] == str(tmp_path / "new")
        assert report["mass_g"] == pytest.approx(8 / 6 * 1.24e-3)

    async def test_repeated_face_counts_once(self, tools, monkeypatch):
        self.solve_with(monkeypatch, 1, (-2, 0, 0))
        report = await tools["run_static_analysis"](
            "part", ["Face1"], [{"faces": ["Face2", "Face2"], "pressure_mpa": 1}]
        )
        assert report["applied_force_n"] == [2, 0, 0]

    async def test_static_warnings(self, tools, monkeypatch):
        self.solve_with(monkeypatch, 100, (0, 0, 0), moved=2)
        report = await tools["run_static_analysis"](
            "part", ["Face1"], [{"faces": ["Face2"], "force": [1, 0, 0]}]
        )
        text = " ".join(report["warnings"])
        for reason in ("do not balance", "yields", "too large"):
            assert reason in text

    async def test_weight(self, tools, monkeypatch):
        self.solve_with(monkeypatch, 1, (0, 0, 1.6221e-5))
        report = await tools["run_static_analysis"](
            "part", ["Face1"], acceleration=[0, 0, -9.81]
        )
        assert report["applied_force_n"][2] == pytest.approx(-1.6e-5, abs=1e-6)
        assert report["warnings"] == []

    async def test_modal(self, tools, monkeypatch):
        mode = analysis.solve_modal.__globals__["Mode"](97.2, (0, 0, 1))
        monkeypatch.setattr(analysis, "solve_modal", lambda *_: [mode])
        report = await tools["run_modal_analysis"]("part", ["Face1"], modes=1)
        assert report["modes"] == [
            {"frequency_hz": 97.2, "movement": {"x": 0, "y": 0, "z": 1}}
        ]
        assert report["elements"] == 1

    async def test_mesh_that_lost_a_face(self, tools):
        with pytest.raises(FemError, match="does not reproduce Face3"):
            await tools["run_modal_analysis"]("part", ["Face3"])

    @pytest.mark.parametrize(
        ("arguments", "reason"),
        [
            ({"fixed_faces": []}, "at least one fixed"),
            ({"loads": []}, "nothing to calculate"),
            ({"loads": [{"force": [0, 0, 1]}]}, "needs its faces"),
            ({"loads": [{"faces": ["Face2"]}]}, "either force or pressure"),
            ({"loads": [{"faces": ["Face2"], "newtons": 1}]}, "Unknown keys"),
            ({"loads": [{"faces": ["Face2"], "force": [1, 2]}]}, "three numbers"),
            ({"loads": [{"faces": ["Face2"], "force": [0, 0, 0]}]}, "not zero"),
            ({"loads": [{"faces": ["Face2"], "pressure_mpa": 0}]}, "not zero"),
            ({"loads": [{"faces": ["Face1"], "pressure_mpa": 1}]}, "at once: Face1"),
            ({"loads": [{"faces": ["Edge1"], "pressure_mpa": 1}]}, "Not a face"),
            ({"element_size_mm": 0}, "must be positive"),
            ({"output_dir": "/elsewhere"}, "outside workspace"),
        ],
    )
    async def test_static_rejects(self, tools, arguments, reason):
        good = {
            "object_name": "part",
            "fixed_faces": ["Face1"],
            "loads": [{"faces": ["Face2"], "force": [1, 0, 0]}],
        }
        with pytest.raises(ValueError, match=reason):
            await tools["run_static_analysis"](**{**good, **arguments})

    @pytest.mark.parametrize(
        ("faces", "modes", "reason"),
        [([], 1, "fixed face"), (["Face1"], 0, "between 1"), (["Face9"], 1, "Face3")],
    )
    async def test_modal_rejects(self, tools, faces, modes, reason):
        with pytest.raises(ValueError, match=reason):
            await tools["run_modal_analysis"]("part", faces, modes)
