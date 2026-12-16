"""Export an assembly to STEP and check every piece after reading it back."""

import hashlib
import json
from pathlib import Path

import FreeCAD as App
import Part

from freecad_mcp.payloads.common import (
    exact_box,
    find_document,
    object_color,
    solid_leaves,
    world_shape,
)

MIN_VOLUME_TOLERANCE = 1e-3  # mm3


def sha256(path):
    """Return the SHA-256 of a file."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def describe(shape):
    """Return the figures compared before and after."""
    return {"volume_mm3": shape.Volume, "box_mm": list(exact_box(shape))}


def write_step(pieces, path, with_colors):
    """Write global copies of the pieces from a temporary document.

    Exporting the original objects drops the placements of their groups.
    """
    previous = App.ActiveDocument
    doc = App.newDocument("StepExport", hidden=True, temp=True)
    try:
        copies = []
        for obj, shape in pieces:
            copy = doc.addObject("Part::Feature", obj.Name)
            copy.Label = obj.Label
            copy.Shape = shape
            color = object_color(obj) if with_colors else None
            if color and copy.ViewObject is not None:
                copy.ViewObject.ShapeColor = color
            copies.append(copy)
        doc.recompute()
        if with_colors:
            import ImportGui

            ImportGui.export(copies, path)
        else:
            Part.export(copies, path)
    finally:
        App.closeDocument(doc.Name)
        if previous is not None:
            App.setActiveDocument(previous.Name)


def box_distance(a, b):
    """Return the largest difference between two boxes."""
    return max(abs(p - q) for p, q in zip(a, b, strict=True))


def compare(pieces, imported, position_tol, volume_rtol):
    """Match each original solid with the closest imported one and compare.

    The overall volume and limits cannot reveal a piece displaced inside the
    assembly, so the check goes solid by solid.
    """
    pending = [(solid, describe(solid)) for solid in imported.Solids]
    checks, problems = [], []
    for obj, shape in pieces:
        for solid in shape.Solids:
            before = describe(solid)
            if not pending:
                problems.append(f"{obj.Name}: missing in the STEP file")
                continue
            index = min(
                range(len(pending)),
                key=lambda i: (
                    box_distance(before["box_mm"], pending[i][1]["box_mm"]),
                    abs(before["volume_mm3"] - pending[i][1]["volume_mm3"]),
                ),
            )
            found, after = pending.pop(index)
            moved = box_distance(before["box_mm"], after["box_mm"])
            lost = abs(before["volume_mm3"] - after["volume_mm3"])
            if moved > position_tol:
                problems.append(f"{obj.Name}: limits differ by {moved:.6g} mm")
            if lost > max(MIN_VOLUME_TOLERANCE, before["volume_mm3"] * volume_rtol):
                problems.append(f"{obj.Name}: volume differs by {lost:.6g} mm3")
            if not found.isClosed() or found.Volume <= 0:
                problems.append(f"{obj.Name}: open or inverted solid")
            checks.append({"object": obj.Name, "source": before, "step": after})
    if pending:
        problems.append(f"{len(pending)} solids in the STEP file have no source")
    return checks, problems


def main(params):
    """Export, read back, compare and optionally write a manifest."""
    doc = find_document(params["doc_name"])
    objects = solid_leaves(doc, params["object_names"], params["exclude"])
    if not objects:
        raise ValueError("Nothing to export: the selection has no solids")
    pieces = [(o, world_shape(o)) for o in objects]
    invalid = [o.Name for o, s in pieces if not s.isValid()]
    if invalid:
        raise ValueError("Invalid geometry in: {}".format(", ".join(invalid)))

    path = params["file_path"]
    with_colors = bool(App.GuiUp and params["keep_colors"])
    write_step(pieces, path, with_colors)
    imported = Part.read(path)
    if imported.isNull() or not imported.isValid():
        raise ValueError(f"The STEP file written is not valid: {path}")
    checks, problems = compare(
        pieces, imported, params["position_tolerance"], params["volume_rtol"]
    )

    if params["manifest_path"]:
        source = doc.FileName
        manifest = {
            "file": Path(path).name,
            "sha256": sha256(path),
            "source": Path(source).name if source else None,
            "source_sha256": sha256(source) if source else None,
            "units": "mm",
            "freecad": ".".join(App.Version()[:3]),
            "verified": not problems,
            "problems": problems,
            "solids": checks,
        }
        Path(params["manifest_path"]).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return {
        "success": True,
        "verified": not problems,
        "problems": problems,
        "path": path,
        "sha256": sha256(path),
        "object_count": len(objects),
        "solid_count": len(imported.Solids),
        "colors": with_colors,
        "manifest_path": params["manifest_path"],
    }
