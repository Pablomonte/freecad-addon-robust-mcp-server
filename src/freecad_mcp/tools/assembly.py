"""Assembly tools for FreeCAD Robust MCP Server.

Checks and outputs for models made of many pieces inside groups: verified STEP
export, interferences, clearance along a movement, parts list, documentation
renders and an HTML viewer. They only read the document.
"""

from collections.abc import Awaitable, Callable
from functools import cache
from pathlib import Path
from typing import Any, Literal

from freecad_mcp.config import get_config
from freecad_mcp.payloads import build_payload
from freecad_mcp.tools.jobs import run_code
from freecad_mcp.utils.paths import validate_workspace_path

ASSETS = Path(__file__).parent.parent / "assets"

VIEWER_TEXT = {
    "en": {
        "lang": "en",
        "decimal": ".",
        "play": "Play",
        "pause": "Pause",
        "reset": "Reset view",
        "travel": "Travel",
        "limit": "Limit",
        "hint": "Drag: turn · Wheel or pinch: zoom · Right button: move",
        "hintEmbed": "Drag: turn · Ctrl + wheel: zoom",
        "noWebgl": "The 3D viewer could not start: this browser has no WebGL.",
    },
    "es": {
        "lang": "es",
        "decimal": ",",
        "play": "Reproducir",
        "pause": "Pausar",
        "reset": "Vista general",
        "travel": "Recorrido",
        "limit": "Límite",
        "hint": "Arrastrar: girar · Rueda o pellizco: acercar · Botón derecho: desplazar",
        "hintEmbed": "Arrastrar: girar · Ctrl + rueda: acercar",
        "noWebgl": "No se pudo iniciar el visor 3D: el navegador no tiene WebGL.",
    },
}
MOTION_KEYS = {
    "fixed": set(),
    "rotate": {"point", "axis"},
    "translate": {"direction"},
    "follow": {"pivot", "axis", "point"},
}


def _check_path(path: str | None, extension: str) -> None:
    """Validate an output file against the workspace policy."""
    if path is not None:
        validate_workspace_path(
            path,
            allowed_extensions={extension},
            must_exist=False,
            workspace_root=get_config().workspace_root,
        )


def _check_motion(group: dict[str, Any]) -> None:
    """Check the motion of a viewer group before doing the slow part."""
    motion = group.get("motion") or {"type": "fixed"}
    kind = motion.get("type")
    if kind not in MOTION_KEYS:
        raise ValueError(
            f"Unknown motion {kind!r} in group {group.get('name')!r}; "
            f"use one of: {', '.join(sorted(MOTION_KEYS))}"
        )
    missing = MOTION_KEYS[kind] - set(motion)
    if missing:
        raise ValueError(
            f"The {kind} motion of group {group.get('name')!r} needs: "
            f"{', '.join(sorted(missing))}"
        )


@cache
def viewer_template() -> str:
    """Return the viewer page with three.js inside, so it opens offline."""
    page = (ASSETS / "motion_viewer.html").read_text(encoding="utf-8")
    library = (ASSETS / "three.r128.min.js").read_text(encoding="utf-8")
    return page.replace("/*__THREE__*/", library.replace("</script", "<\\/script"))


def register_assembly_tools(mcp: Any, get_bridge: Callable[[], Awaitable[Any]]) -> None:
    """Register assembly tools with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance.
        get_bridge: Async function to get the active bridge.
    """

    @mcp.tool()
    async def export_verified_step(
        file_path: str,
        object_names: list[str] | None = None,
        exclude: list[str] | None = None,
        manifest_path: str | None = None,
        keep_colors: bool = True,
        position_tolerance: float = 1e-5,
        volume_tolerance: float = 1e-4,
        doc_name: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Export an assembly to STEP, read it back and compare every solid.

        Prefer it to `export_step` when the file leaves the house (supplier,
        manual, another CAD): it keeps the name and color of each piece and
        detects pieces lost or displaced, which the total volume and size of the
        assembly do not reveal.

        Args:
            file_path: Output .step file.
            object_names: Pieces or groups to export; groups include what they
                contain at any depth. All the pieces if None.
            exclude: Pieces or groups to leave out (reference bodies).
            manifest_path: Optional .json with the check of each solid and the
                SHA-256 of the source document and of the STEP file.
            keep_colors: Write the display colors. Only with GUI.
            position_tolerance: Accepted difference of the limits, in mm.
            volume_tolerance: Accepted relative difference of volume. B-spline
                faces integrate slightly differently after a round trip.
            doc_name: Document to export from. Uses active document if None.
            background: Start it as a job and return its `job_id`. A couple of
                hundred pieces take about half a minute.

        Returns:
            Dictionary with:
                - verified: True if every solid came back the same
                - problems: What differs, piece by piece
                - path, sha256, object_count, solid_count, colors
        """
        _check_path(file_path, ".step")
        _check_path(manifest_path, ".json")
        params = {
            "doc_name": doc_name,
            "object_names": object_names,
            "exclude": exclude,
            "file_path": file_path,
            "manifest_path": manifest_path,
            "keep_colors": keep_colors,
            "position_tolerance": position_tolerance,
            "volume_rtol": volume_tolerance,
        }
        bridge = await get_bridge()
        code = build_payload("export_step", params)
        return await run_code(bridge, code, "Verified STEP export", background)

    @mcp.tool()
    async def check_interferences(
        object_names: list[str] | None = None,
        exclude: list[str] | None = None,
        accepted_pairs: list[list[str]] | None = None,
        tolerance_mm3: float = 1e-3,
        doc_name: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Find the pieces of an assembly that occupy the same space.

        Compares every pair of pieces in global coordinates and measures their
        common volume. Run it after each regeneration of the model.

        Args:
            object_names: Pieces or groups to check. All the pieces if None.
            exclude: Pieces or groups to leave out.
            accepted_pairs: Overlaps already known and accepted, as pairs of
                name prefixes: a press fit, a thread modeled solid. They are
                reported apart.
            tolerance_mm3: Common volume under which the pieces only touch.
            doc_name: Document to check. Uses active document if None.
            background: Start it as a job and return its `job_id`. Needed for
                assemblies: hundreds of pieces take minutes.

        Returns:
            Dictionary with:
                - clean: True if there are no interferences nor failed comparisons
                - interferences: Pairs, common volume and where, largest first
                - same_component: Overlaps within one group, usually a
                  simplification of the model
                - accepted: Overlaps listed in `accepted_pairs`
                - errors: Pairs that could not be compared. Not proven clean.
                - piece_count, pairs_compared
        """
        if any(len(pair) != 2 for pair in accepted_pairs or ()):
            raise ValueError("Each accepted pair needs two name prefixes")
        params = {
            "doc_name": doc_name,
            "object_names": object_names,
            "exclude": exclude,
            "accepted_pairs": accepted_pairs or [],
            "tolerance_mm3": tolerance_mm3,
        }
        bridge = await get_bridge()
        code = build_payload("interferences", params)
        return await run_code(bridge, code, "Interference check", background)

    @mcp.tool()
    async def check_motion_clearance(
        moving: list[str],
        axis_point: list[float],
        direction: list[float],
        start: float,
        stop: float,
        step: float = 1.0,
        motion: Literal["rotate", "translate"] = "rotate",
        fixed: list[str] | None = None,
        exclude: list[str] | None = None,
        clearance_mm: float = 5.0,
        tolerance_mm3: float = 1e-3,
        doc_name: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Check that some pieces do not hit the rest along their travel.

        Moves copies of the pieces; the document does not change. An assembly
        without interferences at rest may still rub halfway: use a fine step
        around the angles where the distance is smallest.

        Args:
            moving: Pieces or groups that move together.
            axis_point: A point [x, y, z] of the axis, in global coordinates.
                Ignored by `translate`.
            direction: Direction [x, y, z] of the axis or of the displacement.
            start: First position, relative to the model: degrees or mm.
            stop: Last position.
            step: Distance between positions.
            motion: `rotate` or `translate`.
            fixed: Pieces or groups to check against. All the others if None.
            exclude: Pieces to leave out, such as the ones that move with
                another law (a link, the carriage that drives the turn).
            clearance_mm: Distance under which the gap is reported.
            tolerance_mm3: Common volume under which the pieces only touch.
            doc_name: Document to check. Uses active document if None.
            background: Start it as a job and return its `job_id`.

        Returns:
            Dictionary with:
                - clean: True if nothing collides
                - colliding_positions and collisions: Where, what and how much
                - tightest: Smallest gap found, if under `clearance_mm`
                - clearance: Smallest gap at each position, if under it
                - positions_checked
        """
        if step <= 0 or stop < start:
            raise ValueError("step must be positive and stop not before start")
        params = {
            "doc_name": doc_name,
            "moving": moving,
            "fixed": fixed,
            "exclude": exclude,
            "motion": motion,
            "axis_point": axis_point,
            "direction": direction,
            "start": start,
            "stop": stop,
            "step": step,
            "clearance_mm": clearance_mm,
            "tolerance_mm3": tolerance_mm3,
        }
        bridge = await get_bridge()
        code = build_payload("sweep", params)
        return await run_code(bridge, code, "Motion clearance check", background)

    @mcp.tool()
    async def get_parts_list(
        object_names: list[str] | None = None,
        exclude: list[str] | None = None,
        by_component: bool = True,
        csv_path: str | None = None,
        doc_name: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Count the pieces of an assembly, joining the identical ones.

        Use it to check the quantities of a bill of materials against the
        model. Identical means same volume, area and topology, in any position;
        a mirrored piece also counts as identical.

        Args:
            object_names: Pieces or groups to count. All the pieces if None.
            exclude: Pieces or groups to leave out.
            by_component: Count each group apart instead of the whole assembly.
            csv_path: Optional .csv file to write.
            doc_name: Document to read. Uses active document if None.
            background: Start it as a job and return its `job_id`.

        Returns:
            Dictionary with:
                - parts: component, label, quantity, size_mm (box of the first
                  one, largest side first), volume_mm3 and objects
                - piece_count, distinct
        """
        _check_path(csv_path, ".csv")
        params = {
            "doc_name": doc_name,
            "object_names": object_names,
            "exclude": exclude,
            "by_component": by_component,
            "csv_path": csv_path,
        }
        bridge = await get_bridge()
        code = build_payload("parts_list", params)
        return await run_code(bridge, code, "Parts list", background)

    @mcp.tool()
    async def render_views(
        output_dir: str,
        views: list[dict[str, Any]],
        colors: dict[str, list[float]] | None = None,
        background_color: Literal["White", "Black", "Transparent"] = "White",
        size: list[int] | None = None,
        crop: bool = True,
        doc_name: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Render chosen pieces of an assembly for a manual. Requires GUI mode.

        Unlike `get_screenshot`, each image shows only the pieces asked for,
        framed on them and trimmed, and repeating it gives the same image. The
        display is left as it was. Writes `views.json` with the SHA-256 of the
        source document, to know whether the images are up to date.

        Args:
            output_dir: Folder for the PNG files.
            views: One dictionary per image:
                - name: File name without extension
                - objects: Pieces or groups to show; all of them if missing
                - exclude: Pieces or groups to hide
                - direction: isometric (default), isometric_below, front, back,
                  left, right, top or bottom
                - size: [width, height] in pixels, before trimming
            colors: Color [r, g, b], 0 to 1, by object name prefix. Documents
                saved without GUI have no colors.
            background_color: White, Black or Transparent.
            size: Default [width, height] in pixels.
            crop: Trim the empty border.
            doc_name: Document to render. Uses active document if None.
            background: Start it as a job and return its `job_id`.

        Returns:
            Dictionary with success, output_dir, source_sha256 and views.
        """
        if not views:
            raise ValueError("There are no views to render")
        for view in views:
            name = view.get("name", "")
            if not name or Path(name).name != name:
                raise ValueError(f"Not a valid image name: {name!r}")
            _check_path(str(Path(output_dir) / f"{name}.png"), ".png")
        params = {
            "doc_name": doc_name,
            "output_dir": output_dir,
            "views": views,
            "colors": colors or {},
            "background": background_color,
            "size": size or [1400, 1000],
            "crop": crop,
        }
        bridge = await get_bridge()
        code = build_payload("render_views", params)
        return await run_code(bridge, code, "Render views", background)

    @mcp.tool()
    async def export_html_viewer(
        file_path: str,
        groups: list[dict[str, Any]],
        title: str,
        control: dict[str, Any] | None = None,
        simplify: list[str] | None = None,
        language: Literal["en", "es"] = "en",
        deflection: float = 0.4,
        doc_name: str | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Export an assembly to one HTML file with a 3D view that can move.

        The page needs neither a server nor a connection: it can be sent by
        mail or put in a manual. Add `?embed` to the address for an iframe and
        `?at=12` to show a fixed position.

        Args:
            file_path: Output .html file.
            groups: One dictionary per set of pieces that moves together:
                - name: Shown next to its visibility box
                - objects: Pieces or groups. One set may leave it out: it takes
                  whatever the others left
                - exclude: Pieces or groups to leave out
                - color: [r, g, b], 0 to 1. The display color if missing
                - opacity: 0 to 1. Use about 0.15 for walls
                - motion: How it follows the control value:
                    - {type: "rotate", point, axis, ratio}: turns `ratio`
                      degrees (default 1) per unit
                    - {type: "translate", direction, per_unit}: slides
                    - {type: "follow", pivot, axis, point, ratio, components}:
                      is carried by `point`, which turns about `pivot`, without
                      turning itself: a link bar. `components` [0, 0, 1] keeps
                      only Z: a carriage on a guide
            title: Title of the page.
            control: Value that moves the groups: min, max and optionally unit
                (default "°"), decimals, cycle_s (seconds per cycle),
                min_reason and max_reason (what stops it there) and azimuth
                (initial view, degrees). A still viewer if None.
            simplify: Pieces or groups to draw as a plain cylinder or box.
                Modeled threads, knurls and the like: one thread alone may take
                24,000 triangles.
            language: Language of the interface.
            deflection: Mesh tolerance in mm. Raise it if the file is too big.
            doc_name: Document to export. Uses active document if None.
            background: Start it as a job and return its `job_id`.

        Returns:
            Dictionary with path, bytes, triangles and the heaviest pieces, the
            candidates for `simplify` if the file is too big.
        """
        _check_path(file_path, ".html")
        if not groups or any("name" not in g for g in groups):
            raise ValueError("Each group needs a name, and there must be at least one")
        for group in groups:
            _check_motion(group)
        if sum(1 for g in groups if not g.get("objects")) > 1:
            raise ValueError("Only one group can go without objects")
        if control is not None:
            defaults = {"unit": "°", "decimals": 1, "cycle_s": 9}
            control = {"min_reason": "", "max_reason": "", **defaults, **control}
            if not control.get("min", 0) < control.get("max", 0):
                raise ValueError("The control needs min and max, with min < max")
        params = {
            "doc_name": doc_name,
            "file_path": file_path,
            "groups": groups,
            "title": title,
            "control": control,
            "simplify": simplify,
            "text": VIEWER_TEXT[language],
            "deflection": deflection,
            "template": viewer_template(),
        }
        bridge = await get_bridge()
        code = build_payload("motion_viewer", params)
        return await run_code(bridge, code, "HTML viewer", background)
