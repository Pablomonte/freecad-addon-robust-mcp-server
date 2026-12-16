"""Fabrication tools for FreeCAD Robust MCP Server.

Files for the workshop: cutting DXF, flat patterns and drilling templates. All
but `export_face_dxf` work without FreeCAD, and all of them write on the machine
of the MCP server.
"""

import asyncio
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Image

from freecad_mcp.config import get_config
from freecad_mcp.fabrication import CutPiece, flat_pattern, inspect_dxf, write_cut_dxf
from freecad_mcp.payloads import build_payload
from freecad_mcp.tools.jobs import run_code
from freecad_mcp.utils.paths import validate_workspace_path

Language = Literal["en", "es"]


def _resolve(path: str, extension: str, *, must_exist: bool = False) -> Path:
    """Validate a path against the workspace policy and return it resolved."""
    return validate_workspace_path(
        path,
        allowed_extensions={extension},
        must_exist=must_exist,
        workspace_root=get_config().workspace_root,
    )


def register_fabrication_tools(
    mcp: Any, get_bridge: Callable[[], Awaitable[Any]]
) -> None:
    """Register fabrication tools with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance.
        get_bridge: Async function to get the active bridge.
    """

    @mcp.tool()
    async def create_cut_dxf(
        file_path: str,
        pieces: list[dict[str, Any]],
        dimensions: bool = True,
        language: Language = "en",
        decimals: int = 1,
    ) -> dict[str, Any]:
        """Write a 1:1 DXF to cut and drill pieces, with a layer per operation.

        Layers: CUT, FOLD, THROUGH_D4_5 (Ø4.5 through), HOLE_D8_P13 (Ø8, 13
        deep), BACK_D8_P13 (from the opposite face), EDGE_D3_P25 (into an edge),
        MARK, DIMENSIONS and TEXT. Does not need FreeCAD.

        Args:
            file_path: Output .dxf file.
            pieces: One dictionary per piece, in mm:
                - label: Code, name, material, quantity and which face is drawn
                - size: [width, height] of a rectangular piece, or
                - outline: Closed outline, as [x, y] points or as segments
                  {type: "line", start, end} and {type: "arc", center, radius,
                  start, end} (degrees, counterclockwise)
                - openings: More outlines, inside the piece
                - holes: {center, diameter, depth, back, tag}; through if it
                  has no depth
                - edge_holes: {at, inward, diameter, depth, tag}; `inward` is
                  a unit vector such as [1, 0]
                - folds: {start, end}
                - marks: {center, tag}, crosses where another part goes
                - reference_x (left, right) and reference_y (bottom, top):
                  Edges that the dimensions start from
            dimensions: Add dimensions and labels, on their own layers.
            language: Language of the layers and decimal mark of the dimensions.
            decimals: Decimals of the dimensions.

        Returns:
            The report of `inspect_dxf` on the file written.
        """
        path = _resolve(file_path, ".dxf")
        built = [
            CutPiece.from_spec(p, language=language, decimals=decimals) for p in pieces
        ]
        return write_cut_dxf(path, built, dimensions=dimensions)

    @mcp.tool()
    async def export_face_dxf(
        object_name: str,
        file_path: str,
        face_number: int | None = None,
        label: str | None = None,
        dimensions: bool = True,
        language: Language = "en",
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Write the cutting DXF of a flat face of a solid, at 1:1.

        The outline and the openings go to CUT and each round hole to the layer
        of its diameter and depth: the solid behind the face is measured to
        tell through holes from blind ones. Holes drilled from the other faces
        are not seen: export those faces too, or add them by hand with
        `create_cut_dxf`. For folded sheet metal, export the unfolded solid.

        Args:
            object_name: Object with the face.
            file_path: Output .dxf file.
            face_number: 3 for Face3. The largest flat face if None.
            label: Text under the piece. The object's label if None.
            dimensions: Add dimensions and label, on their own layers.
            language: Language of the layers and decimal mark of the dimensions.
            doc_name: Document to read. Uses active document if None.

        Returns:
            The report of `inspect_dxf`, plus `face`, `normal` and
            `approximated_curves` (curves turned into short lines).
        """
        path = _resolve(file_path, ".dxf")
        params = {
            "doc_name": doc_name,
            "object_name": object_name,
            "face_number": face_number,
        }
        bridge = await get_bridge()
        code = build_payload("face_outline", params)
        face = await run_code(bridge, code, "Face outline", False)
        piece = CutPiece(label or face["label"], language=language)
        for contour in [face["outline"], *face["openings"]]:
            piece.add_contour(contour)
        for hole in face["holes"]:
            piece.hole(**hole)
        report = write_cut_dxf(path, [piece], dimensions=dimensions)
        extra = ("face", "normal", "approximated_curves")
        return {**report, **{key: face[key] for key in extra}}

    @mcp.tool(name="inspect_dxf")
    async def inspect_dxf_tool(file_path: str) -> dict[str, Any]:
        """Report what a DXF contains and what its readers will miss.

        Check with it every DXF before sending it: size (a scale or unit
        mistake shows at once), holes by layer and diameter, and entities that
        FreeCAD skips. Does not need FreeCAD.

        Args:
            file_path: DXF file to read.

        Returns:
            Dictionary with version, units, size_mm, entities, layers, holes,
            texts and warnings.
        """
        return inspect_dxf(_resolve(file_path, ".dxf", must_exist=True))

    @mcp.tool()
    async def preview_dxf(file_path: str, png_path: str | None = None) -> Image:
        """Draw a DXF as an image, colored by layer. Does not need FreeCAD.

        Args:
            file_path: DXF file to draw.
            png_path: Optional .png file to keep the image.

        Returns:
            The image.
        """
        from freecad_mcp.fabrication.preview import preview_dxf as draw_dxf

        source = _resolve(file_path, ".dxf", must_exist=True)
        with tempfile.TemporaryDirectory() as folder:
            target = (
                _resolve(png_path, ".png") if png_path else Path(folder) / "dxf.png"
            )
            await asyncio.to_thread(draw_dxf, source, target)
            return Image(data=target.read_bytes(), format="png")

    @mcp.tool()
    async def calculate_flat_pattern(
        legs: list[float],
        angles: list[float],
        thickness: float,
        inner_radius: float,
        k_factor: float = 0.4,
    ) -> dict[str, Any]:
        """Calculate what to cut and where to fold for a sheet metal profile.

        Args:
            legs: Outer length of each leg, up to the virtual sharp corner.
            angles: Degrees each fold turns the sheet; one less than legs.
            thickness: Sheet thickness in mm.
            inner_radius: Inside bend radius in mm.
            k_factor: Position of the neutral axis. Depends on the press brake:
                confirm it with a test strip before cutting the series.

        Returns:
            Dictionary with length_mm, bend_lines_mm (from the start of the
            first leg) and bend_allowances_mm.
        """
        pattern = flat_pattern(legs, angles, thickness, inner_radius, k_factor)
        return {
            "length_mm": round(pattern.length, 3),
            "bend_lines_mm": [round(v, 3) for v in pattern.bend_lines],
            "bend_allowances_mm": [round(v, 3) for v in pattern.bend_allowances],
        }

    @mcp.tool()
    async def create_drill_template(
        pdf_path: str,
        template: dict[str, Any],
        tiled_pdf_path: str | None = None,
    ) -> dict[str, Any]:
        """Draw a paper template, at 1:1, to mark holes on a part.

        It carries a 100 mm bar and a 50 mm square: measure them on the print
        before drilling. Does not need FreeCAD; needs the `fabrication` extra.

        Args:
            pdf_path: Output .pdf with the whole template on one page.
            template: Description, in mm from the lower left corner, the one
                that rests on the part:
                - title
                - size: [width, height]
                - holes: {center, diameter, label}
                - outlines: {corner, size, label}, parts drawn dashed
                - notes: Lines: where it rests, which face, how many
                - title_at and check_at: [x, y] of the title and of the scale
                  check, to keep them off the holes
                - language: en or es
            tiled_pdf_path: Optional .pdf with the template on A4 pages that
                overlap 10 mm, to print at home and glue.

        Returns:
            Dictionary with the paths and the number of A4 pages.
        """
        from freecad_mcp.fabrication.template import DrillTemplate

        whole = _resolve(pdf_path, ".pdf")
        tiled = _resolve(tiled_pdf_path, ".pdf") if tiled_pdf_path else None
        drawing = DrillTemplate.from_spec(template)
        await asyncio.to_thread(drawing.save_pdf, whole)
        result: dict[str, Any] = {"success": True, "pdf_path": str(whole)}
        if tiled:
            pages = await asyncio.to_thread(drawing.save_tiled_pdf, tiled)
            result |= {"tiled_pdf_path": str(tiled), "a4_pages": pages}
        return result
