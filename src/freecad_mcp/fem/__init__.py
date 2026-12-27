"""Structural analysis with Gmsh and CalculiX.

Plain Python that does not need FreeCAD: it receives the shape as BREP text,
meshes it, solves it and reads the results. Both programs run as separate
processes. Units are millimetres, newtons, megapascals and tonnes.
"""

from freecad_mcp.fem.materials import MATERIALS, Material, get_material
from freecad_mcp.fem.mesh import Mesh, mesh_brep
from freecad_mcp.fem.process import FemError
from freecad_mcp.fem.solver import solve_modal, solve_static

__all__ = [
    "MATERIALS",
    "FemError",
    "Material",
    "Mesh",
    "get_material",
    "mesh_brep",
    "solve_modal",
    "solve_static",
]
