"""MCP tool implementations for FreeCAD.

This package contains all MCP tool definitions for interacting with FreeCAD.
Tools are organized by category:

- execution: Python code execution tools
- documents: Document management tools
- objects: Object creation and manipulation tools
- parts: A whole part in one call, from a list of solids
- partdesign: PartDesign workbench tools
- spreadsheet: Spreadsheet workbench tools for parametric design
- draft: Draft workbench tools (ShapeString for 3D text)
- export: Export functionality tools
- macros: Macro management tools
- view: View and screenshot tools
- validation: Object and document validation tools
- jobs: Background jobs for work that outlasts a request
- assembly: Checks and outputs for assemblies (STEP, interferences, renders)
- fabrication: Cutting DXF, flat patterns and drilling templates
- analysis: Stress, deflection and natural frequencies (Gmsh and CalculiX)
"""

from collections.abc import Awaitable, Callable
from typing import Any

from freecad_mcp.tools.analysis import register_analysis_tools
from freecad_mcp.tools.assembly import register_assembly_tools
from freecad_mcp.tools.documents import register_document_tools
from freecad_mcp.tools.draft import register_draft_tools
from freecad_mcp.tools.enclosure import register_enclosure_tools
from freecad_mcp.tools.execution import register_execution_tools
from freecad_mcp.tools.export import register_export_tools
from freecad_mcp.tools.fabrication import register_fabrication_tools
from freecad_mcp.tools.jobs import register_job_tools
from freecad_mcp.tools.macros import register_macro_tools
from freecad_mcp.tools.objects import register_object_tools
from freecad_mcp.tools.partdesign import register_partdesign_tools
from freecad_mcp.tools.parts import register_part_tools
from freecad_mcp.tools.spreadsheet import register_spreadsheet_tools
from freecad_mcp.tools.validation import register_validation_tools
from freecad_mcp.tools.view import register_view_tools

__all__ = [
    "register_all_tools",
    "register_analysis_tools",
    "register_assembly_tools",
    "register_document_tools",
    "register_draft_tools",
    "register_enclosure_tools",
    "register_execution_tools",
    "register_export_tools",
    "register_fabrication_tools",
    "register_job_tools",
    "register_macro_tools",
    "register_object_tools",
    "register_part_tools",
    "register_partdesign_tools",
    "register_spreadsheet_tools",
    "register_validation_tools",
    "register_view_tools",
]


def register_all_tools(
    mcp: Any,
    get_bridge_func: Callable[[], Awaitable[Any]],
    *,
    enable_unsafe_tools: bool = False,
) -> None:
    """Register all FreeCAD tools with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance (Any due to lack of stubs).
        get_bridge_func: Async function returning the active bridge connection.
        enable_unsafe_tools: Whether to register arbitrary code and macro tools.
    """
    register_execution_tools(
        mcp,
        get_bridge_func,
        enable_unsafe_tools=enable_unsafe_tools,
    )
    register_document_tools(mcp, get_bridge_func)
    register_object_tools(mcp, get_bridge_func)
    register_part_tools(mcp, get_bridge_func)
    register_partdesign_tools(mcp, get_bridge_func)
    register_spreadsheet_tools(mcp, get_bridge_func)
    register_draft_tools(mcp, get_bridge_func)
    register_enclosure_tools(mcp, get_bridge_func)
    register_export_tools(mcp, get_bridge_func)
    if enable_unsafe_tools:
        register_macro_tools(mcp, get_bridge_func)
    register_view_tools(mcp, get_bridge_func)
    register_validation_tools(
        mcp,
        get_bridge_func,
        enable_unsafe_tools=enable_unsafe_tools,
    )
    register_job_tools(
        mcp,
        get_bridge_func,
        enable_unsafe_tools=enable_unsafe_tools,
    )
    register_assembly_tools(mcp, get_bridge_func)
    register_fabrication_tools(mcp, get_bridge_func)
    register_analysis_tools(mcp, get_bridge_func)
