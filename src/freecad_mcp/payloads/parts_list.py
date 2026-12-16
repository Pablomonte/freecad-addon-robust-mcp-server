"""Count the pieces of an assembly, joining the identical ones."""

import csv
from pathlib import Path

from freecad_mcp.payloads.common import (
    component_of,
    exact_box,
    find_document,
    solid_leaves,
    world_shape,
)

COLUMNS = (
    "component",
    "label",
    "quantity",
    "size_mm",
    "volume_mm3",
    "solids",
    "objects",
)


def signature(shape):
    """Return figures that do not change when a piece is moved or turned."""
    return (
        round(shape.Volume, 1),
        round(shape.Area, 1),
        len(shape.Faces),
        len(shape.Edges),
        len(shape.Solids),
    )


def main(params):
    """List the pieces, per component or for the whole assembly."""
    doc = find_document(params["doc_name"])
    objects = solid_leaves(doc, params["object_names"], params["exclude"])
    rows = {}
    for obj in objects:
        shape = world_shape(obj)
        component = component_of(obj) if params["by_component"] else ""
        key = (component, signature(shape))
        if key not in rows:
            box = exact_box(shape)
            size = sorted(
                (round(box[i + 3] - box[i], 2) for i in range(3)), reverse=True
            )
            rows[key] = {
                "component": component,
                "label": obj.Label,
                "quantity": 0,
                "size_mm": size,
                "volume_mm3": round(shape.Volume, 2),
                "solids": len(shape.Solids),
                "objects": [],
            }
        rows[key]["quantity"] += 1
        rows[key]["objects"].append(obj.Name)
    table = list(rows.values())
    if params["csv_path"]:
        with Path(params["csv_path"]).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(COLUMNS)
            for row in table:
                flat = dict(row)
                flat["size_mm"] = " x ".join(f"{v:g}" for v in row["size_mm"])
                flat["objects"] = " ".join(row["objects"])
                writer.writerow([flat[c] for c in COLUMNS])
    return {
        "success": True,
        "piece_count": len(objects),
        "distinct": len(table),
        "parts": table,
        "csv_path": params["csv_path"],
    }
