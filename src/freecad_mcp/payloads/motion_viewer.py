"""Self-contained HTML viewer of an assembly, still or moving."""

import base64
import json
import struct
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

DEFAULT_COLOR = (0.70, 0.74, 0.77)
HEAVIEST = 5
ROUND_TOLERANCE = 0.02  # sides this similar mean a round piece


def pack(code, values):
    """Return numbers as base64 of little-endian binary."""
    return base64.b64encode(struct.pack(f"<{len(values)}{code}", *values)).decode()


def envelope(shape):
    """Return a cylinder or a box that stands for a detailed piece.

    The torus of one modeled thread takes 24,000 triangles; its ring, 100.
    """
    box = exact_box(shape)
    size = [box[i + 3] - box[i] for i in range(3)]
    for axis in range(3):
        across = [size[i] for i in range(3) if i != axis]
        if abs(across[0] - across[1]) < ROUND_TOLERANCE * max(across):
            base = [(box[i] + box[i + 3]) / 2 for i in range(3)]
            base[axis] = box[axis]
            direction = App.Vector(*[float(i == axis) for i in range(3)])
            return Part.makeCylinder(
                max(across) / 2, size[axis], App.Vector(*base), direction
            )
    return Part.makeBox(*size, App.Vector(*box[:3]))


def mesh_group(objects, color, deflection, simple):
    """Merge the pieces by color. Return the meshes and triangles per piece."""
    merged, weight = {}, {}
    for obj in objects:
        shape = world_shape(obj)
        if obj.Name in simple:
            shape = envelope(shape)
        points, triangles = shape.tessellate(deflection)
        tint = tuple(color or object_color(obj) or DEFAULT_COLOR)
        positions, indices = merged.setdefault(tint, ([], []))
        offset = len(positions) // 3
        for p in points:
            positions.extend((p.x, p.y, p.z))
        for triangle in triangles:
            indices.extend(i + offset for i in triangle)
        weight[obj.Name] = len(triangles)
    meshes = [
        {"color": list(tint), "positions": pack("f", p), "indices": pack("I", i)}
        for tint, (p, i) in merged.items()
    ]
    return meshes, weight


def main(params):
    """Tessellate the groups and fill in the template."""
    doc = find_document(params["doc_name"])
    groups, weight, boxes, taken = [], {}, [], set()
    names = params["simplify"]
    simple = {o.Name for o in solid_leaves(doc, names)} if names else set()
    specs = sorted(params["groups"], key=lambda g: not g.get("objects"))
    for spec in specs:  # the group without objects takes whatever is left
        chosen = solid_leaves(doc, spec.get("objects"), spec.get("exclude") or ())
        if not spec.get("objects"):
            chosen = [o for o in chosen if o.Name not in taken]
        repeated = [o.Name for o in chosen if o.Name in taken]
        if repeated:
            raise ValueError("In more than one group: {}".format(", ".join(repeated)))
        taken.update(o.Name for o in chosen)
        meshes, triangles = mesh_group(
            chosen, spec.get("color"), params["deflection"], simple
        )
        weight.update(triangles)
        boxes += [exact_box(world_shape(o)) for o in chosen]
        groups.append(
            {
                "name": spec["name"],
                "opacity": spec.get("opacity", 1.0),
                "motion": spec.get("motion") or {"type": "fixed"},
                "meshes": meshes,
            }
        )
    if not boxes:
        raise ValueError("The viewer has no pieces")
    low = [min(b[i] for b in boxes) for i in range(3)]
    high = [max(b[i + 3] for b in boxes) for i in range(3)]
    data = {
        "title": params["title"],
        "control": params["control"],
        "text": params["text"],
        "box": [low, high],
        "groups": groups,
    }
    # "</" inside a script block would close it
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    html = params["template"].replace("/*__DATA__*/null", payload.replace("</", "<\\/"))
    Path(params["file_path"]).write_text(html, encoding="utf-8")
    heaviest = sorted(weight.items(), key=lambda kv: -kv[1])[:HEAVIEST]
    return {
        "success": True,
        "path": params["file_path"],
        "bytes": len(html.encode()),
        "triangles": sum(weight.values()),
        "heaviest": [{"object": n, "triangles": t} for n, t in heaviest],
        "groups": {g["name"]: len(g["meshes"]) for g in groups},
    }
