"""Write CalculiX input files, run them and read the results."""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from freecad_mcp.fem.materials import Material
from freecad_mcp.fem.mesh import Mesh, Vector
from freecad_mcp.fem.process import FemError, run_program

Stress = tuple[float, float, float, float, float, float]  # xx yy zz xy yz zx

_TOTAL = re.compile(r"total force \(fx,fy,fz\).*\n\s*\n?\s*(\S+)\s+(\S+)\s+(\S+)")


@dataclass
class StaticResult:
    """Displacement and stress at the nodes, and force at the supports."""

    displacements: dict[int, Vector]
    stresses: dict[int, Stress]
    reaction: Vector


@dataclass
class Mode:
    """A way of vibrating.

    Attributes:
        frequency_hz: Natural frequency.
        share: Part of the movement along X, Y and Z. They add up to 1.
    """

    frequency_hz: float
    share: Vector


def von_mises(s: Stress) -> float:
    """Return the von Mises stress."""
    xx, yy, zz, xy, yz, zx = s
    normal = (xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2
    return math.sqrt(0.5 * normal + 3 * (xy**2 + yz**2 + zx**2))


def stress_across(s: Stress, direction: Vector) -> float:
    """Return the normal stress along a direction; positive pulls apart."""
    length = math.hypot(*direction)
    x, y, z = (c / length for c in direction)
    xx, yy, zz, xy, yz, zx = s
    return (
        xx * x * x
        + yy * y * y
        + zz * z * z
        + 2 * (xy * x * y + yz * y * z + zx * z * x)
    )


def _model(mesh: Mesh, material: Material, fixed: Iterable[int]) -> list[str]:
    """Return the part of the input that both analyses share."""
    lines = ["*NODE, NSET=NALL"]
    lines += [f"{n},{x:.9g},{y:.9g},{z:.9g}" for n, (x, y, z) in mesh.nodes.items()]
    lines.append("*ELEMENT, TYPE=C3D10, ELSET=EALL")
    lines += [f"{i},{','.join(map(str, t))}" for i, t in enumerate(mesh.tets, start=1)]
    lines.append("*NSET, NSET=NFIX")
    lines += [f"{n}," for n in sorted(fixed)]
    lines += [
        "*MATERIAL, NAME=BULK",
        "*ELASTIC",
        f"{material.youngs_modulus_mpa},{material.poisson_ratio}",
        "*DENSITY",
        f"{material.density_kg_m3 * 1e-12:.9g}",  # t/mm3
        "*SOLID SECTION, ELSET=EALL, MATERIAL=BULK",
        "*BOUNDARY",
        "NFIX,1,3",
    ]
    return lines


def _solve(lines: list[str], folder: Path, name: str, ccx: str, limit: float) -> None:
    """Write the input file and run CalculiX on it."""
    (folder / f"{name}.inp").write_text("\n".join(lines) + "\n", encoding="utf-8")
    run_program([ccx, name], folder, limit)


def read_frd(path: Path, field: str) -> list[dict[int, tuple[float, ...]]]:
    """Return the nodal values of a field, one dictionary per step or mode.

    Columns have a fixed width: negative numbers leave no space between them.
    """
    blocks: list[dict[int, tuple[float, ...]]] = []
    current: dict[int, tuple[float, ...]] | None = None
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            mark = line[:3]
            if mark == " -4":
                current = {} if line.split()[1] == field else None
                if current is not None:
                    blocks.append(current)
            elif mark == " -3":
                current = None
            elif mark == " -1" and current is not None:
                text = line.rstrip("\n")
                current[int(text[3:13])] = tuple(
                    float(text[i : i + 12]) for i in range(13, len(text), 12)
                )
    return blocks


def solve_static(
    mesh: Mesh,
    material: Material,
    fixed: set[int],
    forces: dict[int, Vector],
    folder: Path,
    ccx: str,
    acceleration: Vector | None = None,
    timeout_s: float = 300,
) -> StaticResult:
    """Solve a linear static load case.

    Args:
        mesh: Mesh of the part.
        material: Its material.
        fixed: Nodes that cannot move.
        forces: Force in newtons by node.
        folder: Where to write ``static.inp`` and the results.
        ccx: Path of CalculiX.
        acceleration: Acceleration in m/s2 that acts on the mass of the part,
            such as (0, 0, -9.81).
        timeout_s: Longest time to wait.

    Raises:
        FemError: If CalculiX fails or gives no results.
    """
    lines = [*_model(mesh, material, fixed), "*STEP", "*STATIC"]
    if forces:
        lines.append("*CLOAD")
        lines += [
            f"{n},{axis},{value:.9g}"
            for n, force in forces.items()
            for axis, value in enumerate(force, start=1)
            if value
        ]
    if acceleration is not None and any(acceleration):
        size = math.hypot(*acceleration)
        x, y, z = (a / size for a in acceleration)
        lines += ["*DLOAD", f"EALL,GRAV,{size * 1000:.9g},{x:.9g},{y:.9g},{z:.9g}"]
    lines += [
        "*NODE PRINT, NSET=NFIX, TOTALS=ONLY",
        "RF",
        "*NODE FILE",
        "U",
        "*EL FILE",
        "S",
        "*END STEP",
    ]
    _solve(lines, folder, "static", ccx, timeout_s)
    displacements = read_frd(folder / "static.frd", "DISP")
    stresses = read_frd(folder / "static.frd", "STRESS")
    total = _TOTAL.search((folder / "static.dat").read_text(encoding="utf-8"))
    if not displacements or not stresses or total is None:
        raise FemError("CalculiX finished without results")
    values = [v for block in (displacements[0], stresses[0]) for v in block.values()]
    if not all(math.isfinite(c) for v in values for c in v):
        raise FemError("The results are not finite: is the part held by its supports?")
    # CalculiX leaves out what is applied right on the supports: the shared edge
    # of a loaded face and a fixed one, and the weight of the supports themselves
    direct = [forces[n] for n in fixed & forces.keys()]
    if acceleration is not None:
        kg = material.mass_g(mesh.volume_at(fixed)) / 1000
        ax, ay, az = acceleration
        direct.append((ax * kg, ay * kg, az * kg))
    x, y, z = (float(total[i + 1]) - sum(f[i] for f in direct) for i in range(3))
    return StaticResult(
        {n: (v[0], v[1], v[2]) for n, v in displacements[0].items()},
        {n: (v[0], v[1], v[2], v[3], v[4], v[5]) for n, v in stresses[0].items()},
        (x, y, z),
    )


def read_frequencies(path: Path) -> list[float]:
    """Return the frequencies in Hz of the eigenvalue table of a .dat file."""
    found: list[float] = []
    inside = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if "E I G E N V A L U E   O U T P U T" in line:
            inside = True
        elif inside and "P A R T I C I P A T I O N" in line:
            break
        elif inside:
            parts = line.split()
            if len(parts) == 5 and parts[0].isdigit():
                found.append(float(parts[3]))
    return found


def solve_modal(
    mesh: Mesh,
    material: Material,
    fixed: set[int],
    count: int,
    folder: Path,
    ccx: str,
    timeout_s: float = 300,
) -> list[Mode]:
    """Find the lowest natural frequencies of the part held by its supports.

    Args:
        mesh: Mesh of the part.
        material: Its material.
        fixed: Nodes that cannot move.
        count: How many modes to find.
        folder: Where to write ``modal.inp`` and the results.
        ccx: Path of CalculiX.
        timeout_s: Longest time to wait.

    Raises:
        FemError: If CalculiX fails or finds fewer modes.
    """
    lines = [
        *_model(mesh, material, fixed),
        "*STEP",
        "*FREQUENCY",
        str(count),
        "*NODE FILE",
        "U",
        "*END STEP",
    ]
    _solve(lines, folder, "modal", ccx, timeout_s)
    frequencies = read_frequencies(folder / "modal.dat")
    shapes = read_frd(folder / "modal.frd", "DISP")
    if len(frequencies) < count or len(shapes) < count:
        raise FemError(f"CalculiX found {len(frequencies)} of {count} modes")
    modes = []
    for frequency, shape in zip(frequencies[:count], shapes, strict=False):
        squares = [sum(v[axis] ** 2 for v in shape.values()) for axis in range(3)]
        total = sum(squares) or 1.0
        share = (squares[0] / total, squares[1] / total, squares[2] / total)
        modes.append(Mode(frequency, share))
    return modes
