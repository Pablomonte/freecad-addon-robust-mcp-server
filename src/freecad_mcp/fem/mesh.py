"""Mesh a BREP solid with Gmsh and work out loads on its faces."""

import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from freecad_mcp.fem.process import FemError, run_program

Vector = tuple[float, float, float]

MAX_NODES = 250_000
_TRI6, _TET10 = 9, 11  # Gmsh element types
# Gauss points of a triangle: r, s, weight. Exact for quadratic functions.
_GAUSS = ((1 / 6, 1 / 6, 1 / 6), (2 / 3, 1 / 6, 1 / 6), (1 / 6, 2 / 3, 1 / 6))

_GEO = """SetFactory("OpenCASCADE");
v() = ShapeFromFile("shape.brep");
Mesh.MeshSizeMax = {size};
Mesh.MeshSizeMin = {smallest};
Mesh.MeshSizeFromCurvature = 12;
Mesh.ElementOrder = 2;
Mesh.HighOrderOptimize = 1;
Mesh.MshFileVersion = 2.2;
Mesh.SaveAll = 1;
"""


def _cross(a: Iterable[float], b: Iterable[float]) -> Vector:
    ax, ay, az = a
    bx, by, bz = b
    return (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)


def _minus(a: Vector, b: Vector) -> Vector:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


@dataclass
class Mesh:
    """Quadratic tetrahedra, and the triangles on each face of the shape.

    Attributes:
        nodes: Coordinates by node number.
        tets: Ten nodes per element, in the order of CalculiX (C3D10).
        faces: Six-node triangles by face number, the N of ``FaceN``.
    """

    nodes: dict[int, Vector]
    tets: list[tuple[int, ...]]
    faces: dict[int, list[tuple[int, ...]]]

    def face_nodes(self, numbers: Iterable[int]) -> set[int]:
        """Return the nodes on some faces."""
        return {n for f in numbers for tri in self.faces[f] for n in tri}

    def _gauss_points(
        self, tri: tuple[int, ...]
    ) -> Iterator[tuple[tuple[float, ...], Vector]]:
        """Yield the shape functions and the weighted normal at each point."""
        points = [self.nodes[n] for n in tri]
        for r, s, weight in _GAUSS:
            t = 1 - r - s
            shape = (
                t * (2 * t - 1),
                r * (2 * r - 1),
                s * (2 * s - 1),
                4 * r * t,
                4 * r * s,
                4 * s * t,
            )
            by_r = (1 - 4 * t, 4 * r - 1, 0, 4 * (t - r), 4 * s, -4 * s)
            by_s = (1 - 4 * t, 0, 4 * s - 1, -4 * r, 4 * r, 4 * (t - s))
            along_r, along_s = (
                [
                    sum(d * p[axis] for d, p in zip(slope, points, strict=True))
                    for axis in range(3)
                ]
                for slope in (by_r, by_s)
            )
            nx, ny, nz = _cross(along_r, along_s)
            yield shape, (nx * weight, ny * weight, nz * weight)

    def face_measures(self, number: int) -> tuple[float, Vector]:
        """Return the area and the center of a face, measured on the mesh."""
        area, moment = 0.0, [0.0, 0.0, 0.0]
        for tri in self.faces[number]:
            for shape, normal in self._gauss_points(tri):
                piece = math.hypot(*normal)
                area += piece
                for axis in range(3):
                    moment[axis] += piece * sum(
                        w * self.nodes[n][axis] for w, n in zip(shape, tri, strict=True)
                    )
        return area, (moment[0] / area, moment[1] / area, moment[2] / area)

    def force_on_faces(self, numbers: list[int], force: Vector) -> dict[int, Vector]:
        """Spread a total force evenly over the area of some faces.

        Equal shares per node would be wrong: in a quadratic triangle the
        corners take nothing and the middle nodes take it all.
        """
        shares: dict[int, float] = {}
        total = 0.0
        for number in numbers:
            for tri in self.faces[number]:
                for shape, normal in self._gauss_points(tri):
                    piece = math.hypot(*normal)
                    total += piece
                    for n, w in zip(tri, shape, strict=True):
                        shares[n] = shares.get(n, 0.0) + w * piece
        return {
            n: (force[0] * s / total, force[1] * s / total, force[2] * s / total)
            for n, s in shares.items()
        }

    def pressure_on_faces(
        self, numbers: list[int], pressure_mpa: float
    ) -> dict[int, Vector]:
        """Return the forces of a pressure that pushes into the material."""
        inner = self._inner_nodes(numbers)
        loads: dict[int, Vector] = {}
        for number in numbers:
            for tri in self.faces[number]:
                a, b, c = (self.nodes[n] for n in tri[:3])
                inwards = _minus(self.nodes[inner[frozenset(tri[:3])]], a)
                flat = _cross(_minus(b, a), _minus(c, a))
                sign = math.copysign(pressure_mpa, pressure_mpa * _dot(flat, inwards))
                for shape, normal in self._gauss_points(tri):
                    for n, w in zip(tri, shape, strict=True):
                        x, y, z = loads.get(n, (0.0, 0.0, 0.0))
                        loads[n] = (
                            x + sign * w * normal[0],
                            y + sign * w * normal[1],
                            z + sign * w * normal[2],
                        )
        return loads

    def volume_at(self, wanted: set[int]) -> float:
        """Return the volume whose weight falls directly on some nodes.

        In a quadratic tetrahedron each middle node takes a fifth of the volume
        and each corner takes a twentieth away.
        """
        volume = 0.0
        for tet in self.tets:
            corners = sum(n in wanted for n in tet[:4])
            middles = sum(n in wanted for n in tet[4:])
            if corners or middles:
                a, b, c, d = (self.nodes[n] for n in tet[:4])
                size = abs(_dot(_cross(_minus(b, a), _minus(c, a)), _minus(d, a))) / 6
                volume += size * (middles / 5 - corners / 20)
        return volume

    def _inner_nodes(self, numbers: list[int]) -> dict[frozenset[int], int]:
        """Return, for each triangle, the opposite corner of its tetrahedron."""
        wanted = {frozenset(tri[:3]) for f in numbers for tri in self.faces[f]}
        found = {}
        for tet in self.tets:
            corners = tet[:4]
            for corner in corners:
                side = frozenset(corners) - {corner}
                if side in wanted:
                    found[side] = corner
        return found


def read_msh(path: Path) -> Mesh:
    """Read a Gmsh 2.2 text file with second-order elements."""
    nodes: dict[int, Vector] = {}
    tets: list[tuple[int, ...]] = []
    faces: dict[int, list[tuple[int, ...]]] = {}
    section = ""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.startswith("$"):
                section = line.strip()
                continue
            parts = line.split()
            if section == "$Nodes" and len(parts) == 4:
                nodes[int(parts[0])] = (
                    float(parts[1]),
                    float(parts[2]),
                    float(parts[3]),
                )
            elif section == "$Elements" and len(parts) > 4:
                kind, tag_count = int(parts[1]), int(parts[2])
                entity = int(parts[4])
                ids = tuple(int(p) for p in parts[3 + tag_count :])
                if kind == _TRI6:
                    faces.setdefault(entity, []).append(ids)
                elif kind == _TET10:
                    # Gmsh and CalculiX swap the last two middle nodes
                    tets.append((*ids[:8], ids[9], ids[8]))
    return Mesh(nodes, tets, faces)


def default_element_size(volume: float, area: float, diagonal: float) -> float:
    """Return an element size of about half the mean thickness, within reason.

    With elements as large as the thickness, the peak at a fillet came out a
    fifth too low.
    """
    half_thickness = volume / area
    return min(max(half_thickness, diagonal / 80), diagonal / 20)


def mesh_brep(
    brep: str,
    element_size_mm: float,
    folder: Path,
    gmsh: str,
    timeout_s: float = 300,
) -> Mesh:
    """Mesh a solid.

    Args:
        brep: The shape as BREP text. Its faces keep their order.
        element_size_mm: Largest element size. Curves get smaller ones.
        folder: Where to write ``shape.brep``, ``shape.geo`` and ``shape.msh``.
        gmsh: Path of the program.
        timeout_s: Longest time to wait.

    Raises:
        FemError: If the shape cannot be meshed or the mesh is too large.
    """
    (folder / "shape.brep").write_text(brep, encoding="utf-8")
    geo = _GEO.format(size=element_size_mm, smallest=element_size_mm / 5)
    (folder / "shape.geo").write_text(geo, encoding="utf-8")
    run_program(
        [gmsh, "shape.geo", "-3", "-format", "msh2", "-o", "shape.msh"],
        folder,
        timeout_s,
    )
    mesh = read_msh(folder / "shape.msh")
    if not mesh.tets:
        raise FemError("Gmsh produced no solid elements: is the shape a valid solid?")
    if len(mesh.nodes) > MAX_NODES:
        raise FemError(
            f"The mesh has {len(mesh.nodes)} nodes and the limit is {MAX_NODES}. "
            f"Use an element_size_mm larger than {element_size_mm:g}, or remove "
            "small details such as threads and engraved text."
        )
    return mesh
