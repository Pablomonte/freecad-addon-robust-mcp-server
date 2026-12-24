"""Export tools for FreeCAD Robust MCP Server.

This module provides tools for exporting FreeCAD documents and objects
to various file formats: STEP, STL, 3MF, OBJ, IGES, and FreeCAD native.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from freecad_mcp.config import get_config
from freecad_mcp.utils.paths import validate_workspace_path


def _validate_export_path(
    path: str,
    extensions: set[str],
    *,
    must_exist: bool = False,
) -> None:
    """Validate a file path against the workspace and extension policy."""
    config = get_config()
    validate_workspace_path(
        path,
        allowed_extensions=extensions,
        must_exist=must_exist,
        workspace_root=config.workspace_root,
    )


def _build_object_selection_code(
    object_names: list[str] | None, *, needs_faces: bool = False
) -> str:
    """Generate Python code for GUI-aware object selection.

    This helper eliminates code duplication across export functions by
    generating the common object selection logic that handles both GUI
    and headless modes appropriately, and the ``_world_shape`` function they
    use to export in global coordinates.

    The generated code raises an error if an object does not exist or has no
    shape, because FreeCAD would write an empty file without complaining.

    Args:
        object_names: Optional list of specific object names to select.
        needs_faces: Whether the format only stores surfaces, as meshes do. Then
            sketches and other shapes without faces are left out.

    Returns:
        Python code string for object selection logic.
    """
    return f"""
# Get objects to export
if {object_names!r} is not None:
    _missing = [n for n in {object_names!r} if doc.getObject(n) is None]
    if _missing:
        _available = [obj.Name for obj in doc.Objects if hasattr(obj, 'Shape')]
        raise ValueError(f"Objects not found: {{_missing}}. Available: {{_available}}")
    objects = [doc.getObject(n) for n in {object_names!r}]
else:
    # The Body stands for its features: exporting both repeats the same solid
    _inside_bodies = {{
        obj.Name
        for body in doc.Objects if body.TypeId == "PartDesign::Body"
        for obj in body.Group
    }}
    _datums = ("App::Origin", "App::Line", "App::Plane", "App::Point")
    objects = [
        obj for obj in doc.Objects
        if hasattr(obj, 'Shape')
        and obj.Name not in _inside_bodies
        and obj.TypeId not in _datums
        # Headless mode has no visibility: export all objects with shapes
        and (not FreeCAD.GuiUp or (obj.ViewObject and obj.ViewObject.Visibility))
    ]
objects = [obj for obj in objects if hasattr(obj, 'Shape')]

_broken = [
    f"{{obj.Name}} ({{obj.getStatusString()}})"
    for obj in objects if obj.Shape.isNull() or not obj.isValid()
]
if _broken:
    raise ValueError(
        f"Nothing was exported, these objects have no valid shape: {{_broken}}. "
        "Find the feature that failed with validate_document and fix it."
    )
if {needs_faces!r}:
    objects = [obj for obj in objects if obj.Shape.Faces]
if not objects:
    raise ValueError("No exportable objects found")

def _world_shape(obj):
    # obj.Shape has only the object's own Placement: without its parents'
    # (App::Part, Body) the pieces of an assembly come out displaced.
    shape = obj.Shape.copy()
    parents = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
    shape.Placement = parents.multiply(shape.Placement)
    return shape
"""


def _build_mesh_code(
    object_names: list[str] | None, mesh_tolerance: float, file_path: str
) -> str:
    """Generate Python code that writes the selected objects to a mesh file.

    Args:
        object_names: Optional list of specific object names to export.
        mesh_tolerance: Mesh approximation tolerance.
        file_path: Output path; its extension decides the format.

    Returns:
        Python code string that expects ``doc`` and sets ``_result_``.
    """
    return f"""
import Mesh
import MeshPart
{_build_object_selection_code(object_names, needs_faces=True)}
# Create mesh from shapes using MeshPart (more reliable than manual tessellation)
final_mesh = Mesh.Mesh()
for obj in objects:
    final_mesh.addMesh(
        MeshPart.meshFromShape(_world_shape(obj), LinearDeflection={mesh_tolerance})
    )
if final_mesh.CountFacets == 0:
    raise ValueError("Nothing was exported: the mesh of these objects is empty")

final_mesh.write({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
    "objects": [obj.Name for obj in objects],
    "facet_count": final_mesh.CountFacets,
}}
"""


def register_export_tools(mcp: Any, get_bridge: Callable[[], Awaitable[Any]]) -> None:
    """Register export-related tools with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance (Any due to lack of stubs).
        get_bridge: Async function returning the active bridge connection.
    """

    @mcp.tool()
    async def export_step(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Export objects to STEP format.

        STEP (Standard for the Exchange of Product Data) is an ISO standard
        for CAD data exchange, widely supported by CAD software.

        Args:
            file_path: Path for the output .step file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
                - objects: Names of the objects exported
        """
        _validate_export_path(file_path, {".step", ".stp"})
        bridge = await get_bridge()

        code = f"""
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Combine shapes
if len(objects) == 1:
    shape = _world_shape(objects[0])
else:
    shape = Part.makeCompound([_world_shape(obj) for obj in objects])

shape.exportStep({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
    "objects": [obj.Name for obj in objects],
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STEP export failed")

    @mcp.tool()
    async def export_stl(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
        mesh_tolerance: float = 0.1,
    ) -> dict[str, Any]:
        """Export objects to STL format.

        STL (Stereolithography) is commonly used for 3D printing and
        rapid prototyping. It represents surfaces as triangular meshes.

        Args:
            file_path: Path for the output .stl file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.
            mesh_tolerance: Mesh approximation tolerance. Lower = finer mesh.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
                - objects: Names of the objects exported
                - facet_count: Number of triangles written
        """
        _validate_export_path(file_path, {".stl"})
        bridge = await get_bridge()

        code = f"""
doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_mesh_code(object_names, mesh_tolerance, file_path)}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STL export failed")

    @mcp.tool()
    async def export_3mf(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
        mesh_tolerance: float = 0.1,
    ) -> dict[str, Any]:
        """Export objects to 3MF format.

        3MF (3D Manufacturing Format) is a modern 3D printing format that
        supports richer data than STL, including colors, materials, and
        print settings. It is increasingly preferred over STL for 3D printing.

        Args:
            file_path: Path for the output .3mf file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.
            mesh_tolerance: Mesh approximation tolerance. Lower = finer mesh.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
                - objects: Names of the objects exported
                - facet_count: Number of triangles written
        """
        _validate_export_path(file_path, {".3mf"})
        bridge = await get_bridge()

        code = f"""
doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_mesh_code(object_names, mesh_tolerance, file_path)}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "3MF export failed")

    @mcp.tool()
    async def export_obj(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
        mesh_tolerance: float = 0.1,
    ) -> dict[str, Any]:
        """Export objects to OBJ format.

        OBJ (Wavefront) is a common 3D model format supported by many
        3D graphics applications and game engines.

        Args:
            file_path: Path for the output .obj file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.
            mesh_tolerance: Mesh approximation tolerance. Lower = finer mesh.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
                - objects: Names of the objects exported
                - facet_count: Number of triangles written
        """
        _validate_export_path(file_path, {".obj"})
        bridge = await get_bridge()

        code = f"""
doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_mesh_code(object_names, mesh_tolerance, file_path)}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "OBJ export failed")

    @mcp.tool()
    async def export_iges(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Export objects to IGES format.

        IGES (Initial Graphics Exchange Specification) is an older but still
        widely supported CAD data exchange format.

        Args:
            file_path: Path for the output .iges file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
                - objects: Names of the objects exported
        """
        _validate_export_path(file_path, {".iges", ".igs"})
        bridge = await get_bridge()

        code = f"""
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Combine shapes
if len(objects) == 1:
    shape = _world_shape(objects[0])
else:
    shape = Part.makeCompound([_world_shape(obj) for obj in objects])

shape.exportIges({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
    "objects": [obj.Name for obj in objects],
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "IGES export failed")

    @mcp.tool()
    async def import_step(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import a STEP file into FreeCAD.

        Args:
            file_path: Path to the .step file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported object names
        """
        _validate_export_path(file_path, {".step", ".stp"}, must_exist=True)
        bridge = await get_bridge()

        code = f"""
import Part
import os

if not os.path.exists({file_path!r}):
    raise FileNotFoundError("File not found: " + repr({file_path!r}))

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    doc = FreeCAD.newDocument("Imported")

# Get object count before import
before_count = len(doc.Objects)

Part.insert({file_path!r}, doc.Name)
doc.recompute()

# Get new objects
new_objects = [obj.Name for obj in doc.Objects[before_count:]]

_result_ = {{
    "success": True,
    "document": doc.Name,
    "objects": new_objects,
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STEP import failed")

    @mcp.tool()
    async def import_stl(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import an STL file into FreeCAD.

        Args:
            file_path: Path to the .stl file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported object
                - object: Name of imported mesh object
        """
        _validate_export_path(file_path, {".stl"}, must_exist=True)
        bridge = await get_bridge()

        code = f"""
import Mesh
import os

if not os.path.exists({file_path!r}):
    raise FileNotFoundError("File not found: " + repr({file_path!r}))

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    doc = FreeCAD.newDocument("Imported")

Mesh.insert({file_path!r}, doc.Name)
doc.recompute()

# Get the last added object (the imported mesh)
mesh_obj = doc.Objects[-1]

_result_ = {{
    "success": True,
    "document": doc.Name,
    "object": mesh_obj.Name,
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STL import failed")

    @mcp.tool()
    async def import_iges(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import an IGES file into FreeCAD.

        Args:
            file_path: Path to the .iges or .igs file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported object names
        """
        _validate_export_path(file_path, {".iges", ".igs"}, must_exist=True)
        bridge = await get_bridge()

        code = f"""
import Part
import os

if not os.path.exists({file_path!r}):
    raise FileNotFoundError("File not found: " + repr({file_path!r}))

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    doc = FreeCAD.newDocument("Imported")

before_count = len(doc.Objects)

Part.insert({file_path!r}, doc.Name)
doc.recompute()

new_objects = [obj.Name for obj in doc.Objects[before_count:]]

_result_ = {{
    "success": True,
    "document": doc.Name,
    "objects": new_objects,
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "IGES import failed")
