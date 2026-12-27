"""Structural analysis tools for FreeCAD Robust MCP Server.

Stress, deflection and natural frequencies of one part. FreeCAD only sends the
shape: Gmsh and CalculiX run on the machine of the MCP server, so the interface
of FreeCAD stays free meanwhile.
"""

import asyncio
import math
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from freecad_mcp.config import get_config
from freecad_mcp.fem import (
    FemError,
    Material,
    Mesh,
    get_material,
    mesh_brep,
    solve_modal,
    solve_static,
)
from freecad_mcp.fem.mesh import Vector, default_element_size
from freecad_mcp.fem.process import find_program
from freecad_mcp.fem.solver import StaticResult, stress_across, von_mises
from freecad_mcp.payloads import build_payload
from freecad_mcp.tools.jobs import run_code
from freecad_mcp.utils.paths import validate_workspace_path

FACE_TOLERANCE = 0.02  # relative difference of area between model and mesh
BALANCE_TOLERANCE = 0.01  # relative difference between loads and reactions


def _face_number(name: str, count: int) -> int:
    """Return the number of a ``FaceN`` name."""
    digits = name.removeprefix("Face")
    if name == digits or not digits.isdigit() or not 1 <= int(digits) <= count:
        raise ValueError(
            f"Not a face of the object: {name!r}. Use Face1 to Face{count}"
        )
    return int(digits)


def _vector(value: Any, what: str) -> Vector:
    """Return three finite numbers as a tuple, not all of them zero."""
    if not isinstance(value, list | tuple) or len(value) != 3:
        raise ValueError(f"{what} needs three numbers [x, y, z]")
    x, y, z = (float(v) for v in value)
    if not all(map(math.isfinite, (x, y, z))) or not any((x, y, z)):
        raise ValueError(f"{what} must be finite and not zero")
    return (x, y, z)


def _check_loads(loads: list[dict[str, Any]]) -> None:
    """Check the loads before doing the slow part."""
    for load in loads:
        if unknown := set(load) - {"faces", "force", "pressure_mpa"}:
            raise ValueError(f"Unknown keys in a load: {', '.join(sorted(unknown))}")
        if not load.get("faces"):
            raise ValueError("Each load needs its faces")
        if ("force" in load) == ("pressure_mpa" in load):
            raise ValueError("Each load needs either force or pressure_mpa")
        if "force" in load:
            _vector(load["force"], "force")
        elif not math.isfinite(load["pressure_mpa"]) or not load["pressure_mpa"]:
            raise ValueError("pressure_mpa must be finite and not zero")


def _check_faces(mesh: Mesh, model: dict[str, Any], numbers: set[int]) -> None:
    """Make sure that the faces of the mesh are the ones asked for."""
    for number in numbers:
        expected = model["faces"][number - 1]
        reach = FACE_TOLERANCE * model["diagonal_mm"]
        if number in mesh.faces:
            area, center = mesh.face_measures(number)
            same_area = math.isclose(
                area, expected["area_mm2"], rel_tol=FACE_TOLERANCE, abs_tol=0.01
            )
            if same_area and math.dist(center, expected["center"]) <= reach:
                continue
        raise FemError(
            f"The mesh does not reproduce Face{number}. Try a smaller element_size_mm."
        )


def _add(total: dict[int, Vector], extra: dict[int, Vector]) -> None:
    """Add some nodal forces to others."""
    for node, (x, y, z) in extra.items():
        a, b, c = total.get(node, (0.0, 0.0, 0.0))
        total[node] = (a + x, b + y, c + z)


def _round(vector: Vector, digits: int = 3) -> list[float]:
    """Return a vector as a list without noise."""
    return [round(c, digits) + 0.0 for c in vector]


def summarize_static(
    mesh: Mesh,
    result: StaticResult,
    material: Material,
    fixed: set[int],
    print_direction: Vector | None,
    support_distance: float,
) -> dict[str, Any]:
    """Return the figures that decide whether the part holds.

    Args:
        mesh: Mesh of the part.
        result: Displacements and stresses at its nodes.
        material: Material of the part.
        fixed: Nodes of the supports.
        print_direction: Normal of the printed layers, if known.
        support_distance: Distance from the supports, in mm, up to which the
            stress is considered local to them.
    """
    stress = {n: von_mises(s) for n, s in result.stresses.items()}
    worst = max(stress, key=stress.__getitem__)
    moved = {n: math.hypot(*u) for n, u in result.displacements.items()}
    farthest = max(moved, key=moved.__getitem__)

    # Cells of the size of that distance: comparing every pair would take minutes
    cells: dict[tuple[int, ...], list[Vector]] = {}

    def cell(point: Vector) -> tuple[int, ...]:
        return tuple(math.floor(c / support_distance) for c in point)

    for n in fixed:
        cells.setdefault(cell(mesh.nodes[n]), []).append(mesh.nodes[n])

    def near_support(node: int) -> bool:
        point = mesh.nodes[node]
        i, j, k = cell(point)
        return any(
            math.dist(point, other) < support_distance
            for di in (-1, 0, 1)
            for dj in (-1, 0, 1)
            for dk in (-1, 0, 1)
            for other in cells.get((i + di, j + dj, k + dk), ())
        )

    away = max((s for n, s in stress.items() if not near_support(n)), default=None)
    strength, factor = material.yield_strength_mpa, material.layer_strength_factor
    summary: dict[str, Any] = {
        "max_von_mises_mpa": stress[worst],
        "max_von_mises_at": _round(mesh.nodes[worst]),
        "max_at_support": near_support(worst),
        "max_von_mises_away_from_supports_mpa": away,
        "max_displacement_mm": moved[farthest],
        "max_displacement_at": _round(mesh.nodes[farthest]),
    }
    if factor < 1 and print_direction is None:
        used = strength * factor / stress[worst] if stress[worst] else None
        basis = "strength between layers in every direction (print_direction unknown)"
    else:
        used = strength / stress[worst] if stress[worst] else None
        basis = "yield strength"
        if factor < 1 and print_direction is not None:
            pull = max(
                stress_across(s, print_direction) for s in result.stresses.values()
            )
            summary["max_layer_tension_mpa"] = max(pull, 0.0)
            between = strength * factor / pull if pull > 0 else None
            if between is not None and (used is None or between < used):
                used, basis = between, "tension between layers"
    summary["safety_factor"] = used
    summary["safety_factor_basis"] = basis
    return summary


def register_analysis_tools(mcp: Any, get_bridge: Callable[[], Awaitable[Any]]) -> None:
    """Register structural analysis tools with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance.
        get_bridge: Async function to get the active bridge.
    """

    async def read_model(
        object_name: str, doc_name: str | None, with_brep: bool
    ) -> dict[str, Any]:
        params = {
            "object_name": object_name,
            "doc_name": doc_name,
            "with_brep": with_brep,
        }
        bridge = await get_bridge()
        code = build_payload("list_faces", params)
        return await run_code(bridge, code, "Read faces", background=False)

    def working_folder(output_dir: str | None, temporary: str) -> Path:
        if output_dir is None:
            return Path(temporary)
        # Files get fixed names; the policy looks at paths with an extension
        checked = validate_workspace_path(
            str(Path(output_dir) / "shape.inp"),
            allowed_extensions={".inp"},
            must_exist=False,
            workspace_root=get_config().workspace_root,
        )
        checked.parent.mkdir(parents=True, exist_ok=True)
        return checked.parent

    @mcp.tool()
    async def list_faces(
        object_name: str, doc_name: str | None = None
    ) -> dict[str, Any]:
        """List the faces of an object with their position, to choose among them.

        Use it to find the FaceN names that `run_static_analysis` and other
        tools ask for. The names change if the model changes.

        Args:
            object_name: Name of the object.
            doc_name: Document containing it. Uses active document if None.

        Returns:
            Dictionary with solid_count, volume_mm3, area_mm2 and faces. Each
            face has its name, type, area_mm2 and center in global coordinates;
            flat faces also the outward normal, and cylindrical ones the
            diameter, the axis and whether they are a hole (is_hole).
        """
        return await read_model(object_name, doc_name, with_brep=False)

    @mcp.tool()
    async def run_static_analysis(
        object_name: str,
        fixed_faces: list[str],
        loads: list[dict[str, Any]] | None = None,
        material: str = "PLA",
        material_properties: dict[str, float] | None = None,
        acceleration: list[float] | None = None,
        print_direction: list[float] | None = None,
        element_size_mm: float | None = None,
        output_dir: str | None = None,
        timeout_s: float = 300,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Calculate the stress and deflection of a part under load.

        Needs Gmsh and CalculiX on the machine of the MCP server. Use
        `list_faces` first to find the faces. Does not change the document.

        It is a linear analysis of a single solid: no contact, bolts, buckling,
        fatigue nor plastic deformation. Printed parts count as solid, so with
        partial infill they are weaker than the result says. Repeat it with half
        the element size: if the stress grows much, it is a sharp corner or the
        edge of a support, and the number there means little.

        Args:
            object_name: Object with one solid.
            fixed_faces: Faces that cannot move, such as ["Face1"].
            loads: One dictionary per load, with `faces` and one of:
                - force: Total [x, y, z] in newtons, spread over the faces
                - pressure_mpa: Pressure that pushes into the material
            material: PLA, PETG, ABS, ALUMINIUM_6061_T6, STEEL_S235,
                STAINLESS_304, or another name with all its properties. The
                values are typical ones, not those of a supplier.
            material_properties: Properties to replace: density_kg_m3,
                youngs_modulus_mpa, poisson_ratio, yield_strength_mpa and
                layer_strength_factor (strength between printed layers divided
                by the strength within them, up to 1).
            acceleration: [x, y, z] in m/s2 that acts on the mass of the part.
                Its own weight is [0, 0, -9.81].
            print_direction: Direction [x, y, z] in which the layers pile up. If
                None, printed materials use the strength between layers in every
                direction.
            element_size_mm: Largest element. Estimated from the thickness if None.
            output_dir: Folder to keep the mesh, the CalculiX input and the
                results (.frd, which FreeCAD opens). Discarded if None.
            timeout_s: Longest time for each program.
            doc_name: Document containing the object. Uses active document if None.

        Returns:
            Dictionary with:
                - safety_factor: Strength divided by the highest stress. Under 1
                  the part yields; 2 or more is usual
                - safety_factor_basis: Which strength decided it
                - max_von_mises_mpa, max_von_mises_at and max_at_support
                - max_von_mises_away_from_supports_mpa: Without the local peak
                  at the supports
                - max_displacement_mm, max_displacement_at
                - applied_force_n, reaction_n: They must cancel out
                - mass_g, material, element_size_mm, nodes, elements, warnings
        """
        loads = loads or []
        _check_loads(loads)
        if not fixed_faces:
            raise ValueError("The part needs at least one fixed face")
        if not loads and acceleration is None:
            raise ValueError(
                "There is nothing to calculate: give loads or acceleration"
            )
        push = None if acceleration is None else _vector(acceleration, "acceleration")
        layers = (
            None
            if print_direction is None
            else _vector(print_direction, "print_direction")
        )
        chosen = get_material(material, material_properties)
        _check_size(element_size_mm)
        gmsh, ccx = _programs()
        model = await read_model(object_name, doc_name, with_brep=True)
        count = len(model["faces"])
        fixed_numbers = [_face_number(f, count) for f in fixed_faces]
        # A face named twice in a load takes its pressure once
        loaded = [
            sorted({_face_number(f, count) for f in load["faces"]}) for load in loads
        ]
        if both := set(fixed_numbers) & {n for faces in loaded for n in faces}:
            raise ValueError(
                f"Fixed and loaded at once: {', '.join(f'Face{n}' for n in both)}"
            )
        size = element_size_mm or _default_size(model)

        def solve(folder: Path) -> dict[str, Any]:
            mesh = mesh_brep(model["brep"], size, folder, gmsh, timeout_s)
            _check_faces(mesh, model, {*fixed_numbers, *(n for f in loaded for n in f)})
            fixed = mesh.face_nodes(fixed_numbers)
            forces: dict[int, Vector] = {}
            for load, numbers in zip(loads, loaded, strict=True):
                if "force" in load:
                    force = _vector(load["force"], "force")
                    _add(forces, mesh.force_on_faces(numbers, force))
                else:
                    _add(forces, mesh.pressure_on_faces(numbers, load["pressure_mpa"]))
            result = solve_static(
                mesh, chosen, fixed, forces, folder, ccx, push, timeout_s
            )
            mass = chosen.mass_g(model["volume_mm3"])
            weight = [a * mass / 1000 for a in push or (0.0, 0.0, 0.0)]
            applied = [
                sum(f[axis] for f in forces.values()) + weight[axis]
                for axis in range(3)
            ]
            summary = summarize_static(mesh, result, chosen, fixed, layers, 1.5 * size)
            warnings = _static_warnings(summary, applied, result, forces, model)
            return {
                **summary,
                "applied_force_n": [round(a, 6) + 0.0 for a in applied],
                "reaction_n": [round(r, 6) + 0.0 for r in result.reaction],
                **_describe(mesh, model, chosen, size),
                "warnings": warnings,
            }

        with tempfile.TemporaryDirectory(prefix="freecad-fem-") as temporary:
            folder = working_folder(output_dir, temporary)
            report = await asyncio.to_thread(solve, folder)
        report["output_dir"] = str(folder) if output_dir else None
        return report

    @mcp.tool()
    async def run_modal_analysis(
        object_name: str,
        fixed_faces: list[str],
        modes: int = 5,
        material: str = "PLA",
        material_properties: dict[str, float] | None = None,
        element_size_mm: float | None = None,
        output_dir: str | None = None,
        timeout_s: float = 300,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Calculate the natural frequencies of a part held by some faces.

        A motor or fan that turns near one of them makes the part resonate:
        compare with rpm / 60, and with that value times the number of blades.
        Needs Gmsh and CalculiX on the machine of the MCP server. Does not
        change the document.

        Args:
            object_name: Object with one solid.
            fixed_faces: Faces that cannot move. See `list_faces`.
            modes: How many frequencies to find, from the lowest one, up to 50.
            material: As in `run_static_analysis`.
            material_properties: As in `run_static_analysis`. Only stiffness,
                Poisson's ratio and density matter here.
            element_size_mm: Largest element. Estimated from the thickness if None.
            output_dir: Folder to keep the files. Discarded if None.
            timeout_s: Longest time for each program.
            doc_name: Document containing the object. Uses active document if None.

        Returns:
            Dictionary with:
                - modes: frequency_hz of each one, and movement: which part of
                  it goes along x, y and z
                - mass_g, material, element_size_mm, nodes, elements
        """
        if not fixed_faces:
            raise ValueError("The part needs at least one fixed face")
        if not 1 <= modes <= 50:
            raise ValueError("modes must be between 1 and 50")
        chosen = get_material(material, material_properties)
        _check_size(element_size_mm)
        gmsh, ccx = _programs()
        model = await read_model(object_name, doc_name, with_brep=True)
        numbers = [_face_number(f, len(model["faces"])) for f in fixed_faces]
        size = element_size_mm or _default_size(model)

        def solve(folder: Path) -> dict[str, Any]:
            mesh = mesh_brep(model["brep"], size, folder, gmsh, timeout_s)
            _check_faces(mesh, model, set(numbers))
            fixed = mesh.face_nodes(numbers)
            found = solve_modal(mesh, chosen, fixed, modes, folder, ccx, timeout_s)
            return {
                "modes": [
                    {
                        "frequency_hz": round(m.frequency_hz, 3),
                        "movement": dict(zip("xyz", _round(m.share), strict=True)),
                    }
                    for m in found
                ],
                **_describe(mesh, model, chosen, size),
            }

        with tempfile.TemporaryDirectory(prefix="freecad-fem-") as temporary:
            folder = working_folder(output_dir, temporary)
            report = await asyncio.to_thread(solve, folder)
        report["output_dir"] = str(folder) if output_dir else None
        return report


def _check_size(element_size_mm: float | None) -> None:
    """Reject sizes that Gmsh would take in unexpected ways."""
    if element_size_mm is not None and not 0 < element_size_mm < math.inf:
        raise ValueError("element_size_mm must be positive")


def _programs() -> tuple[str, str]:
    """Return the paths of Gmsh and CalculiX."""
    config = get_config()
    return (
        find_program("gmsh", config.gmsh_path),
        find_program("ccx", config.ccx_path),
    )


def _default_size(model: dict[str, Any]) -> float:
    """Return the element size for a model."""
    return default_element_size(
        model["volume_mm3"], model["area_mm2"], model["diagonal_mm"]
    )


def _describe(
    mesh: Mesh, model: dict[str, Any], material: Material, size: float
) -> dict[str, Any]:
    """Return what both analyses say about the part and its mesh."""
    return {
        "mass_g": material.mass_g(model["volume_mm3"]),
        "material": {
            "name": material.name,
            "density_kg_m3": material.density_kg_m3,
            "youngs_modulus_mpa": material.youngs_modulus_mpa,
            "poisson_ratio": material.poisson_ratio,
            "yield_strength_mpa": material.yield_strength_mpa,
            "layer_strength_factor": material.layer_strength_factor,
        },
        "element_size_mm": round(size, 3),
        "nodes": len(mesh.nodes),
        "elements": len(mesh.tets),
    }


def _static_warnings(
    summary: dict[str, Any],
    applied: list[float],
    result: StaticResult,
    forces: dict[int, Vector],
    model: dict[str, Any],
) -> list[str]:
    """Return what makes the result doubtful."""
    warnings = []
    # Pressures may cancel out, so compare with the sum of sizes
    scale = sum(math.hypot(*f) for f in forces.values()) + math.hypot(*applied)
    if math.dist(applied, [-r for r in result.reaction]) > BALANCE_TOLERANCE * scale:
        warnings.append(
            "The reactions do not balance the loads: do not trust this result"
        )
    if summary["max_at_support"]:
        warnings.append(
            "The highest stress is at a support, where a rigid clamp exaggerates "
            "it. Compare with max_von_mises_away_from_supports_mpa"
        )
    factor = summary["safety_factor"]
    if factor is not None and factor < 1:
        warnings.append("The part yields: beyond that point the figures are not real")
    if summary["max_displacement_mm"] > 0.1 * model["diagonal_mm"]:
        warnings.append(
            "The deflection is too large for a linear analysis: only an estimate"
        )
    return warnings
