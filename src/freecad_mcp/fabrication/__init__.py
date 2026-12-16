"""From the CAD model to the workshop: cutting files, drawings and templates.

Plain Python, usable without FreeCAD and without the MCP server:

- `dxf`: cutting DXF (R12) at 1:1, one layer per operation, with dimensions;
  and a reader to check any DXF before sending it out.
- `bend`: flat pattern of folded sheet metal.
- `layout`: spread labels and balloons without overlaps.
- `sheet`: drawing sheets with title block, dimensions and balloons (PDF).
- `template`: drilling templates printed at 1:1, also tiled on A4.
- `preview`: draw a DXF as PNG to look at it.

`sheet`, `template` and `preview` need matplotlib:
``pip install "freecad-robust-mcp[fabrication]"``.
"""

from freecad_mcp.fabrication.bend import FlatPattern, flat_pattern
from freecad_mcp.fabrication.dxf import CutPiece, inspect_dxf, read_dxf, write_cut_dxf
from freecad_mcp.fabrication.layout import spread, spread_avoiding

__all__ = [
    "CutPiece",
    "FlatPattern",
    "flat_pattern",
    "inspect_dxf",
    "read_dxf",
    "spread",
    "spread_avoiding",
    "write_cut_dxf",
]
