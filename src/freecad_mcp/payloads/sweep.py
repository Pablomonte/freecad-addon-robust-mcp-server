"""Move some pieces through their travel and check them against the rest."""

import FreeCAD as App

from freecad_mcp.payloads.common import (
    boxes_overlap,
    exact_box,
    find_document,
    solid_leaves,
    world_shape,
)

BOX_MARGIN = 0.5  # mm: the box of a turned piece is the fast, approximate one


def positions(start, stop, step):
    """Return the positions from start to stop, both included."""
    count = round((stop - start) / step)
    values = [round(start + i * step, 6) for i in range(count + 1)]
    values = [v for v in values if v <= stop + 1e-9]
    if abs(values[-1] - stop) > 1e-9:
        values.append(stop)
    return values


def moved(shape, motion, point, direction, value):
    """Return a copy of the shape at one position of its travel."""
    copy = shape.copy()
    if motion == "rotate":
        copy.rotate(point, direction, value)
    else:
        copy.translate(App.Vector(direction).normalize().multiply(value))
    return copy


def main(params):
    """Check every position of the travel."""
    doc = find_document(params["doc_name"])
    moving = solid_leaves(doc, params["moving"])
    names = {o.Name for o in moving}
    fixed = [
        o
        for o in solid_leaves(doc, params["fixed"], params["exclude"])
        if o.Name not in names
    ]
    if not moving or not fixed:
        raise ValueError("Both the moving and the fixed selection need solids")
    moving = [(o.Name, world_shape(o)) for o in moving]
    fixed = [(o.Name, s, exact_box(s)) for o in fixed for s in [world_shape(o)]]
    point = App.Vector(*params["axis_point"])
    direction = App.Vector(*params["direction"])
    if direction.Length == 0:
        raise ValueError("The direction cannot be a null vector")

    collisions, clearance = [], []
    near = params["clearance_mm"]
    for value in positions(params["start"], params["stop"], params["step"]):
        closest = None
        for name, shape in moving:
            turned = moved(shape, params["motion"], point, direction, value)
            b = turned.BoundBox
            box = (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)
            for other, other_shape, other_box in fixed:
                if not boxes_overlap(box, other_box, BOX_MARGIN + near):
                    continue
                distance = turned.distToShape(other_shape)[0]
                if distance <= near and (closest is None or distance < closest[0]):
                    closest = (distance, name, other)
                # Not `distance == 0`: pieces that cross with faces almost flush
                # may return 1e-14, and one inside another its distance to the wall
                if not boxes_overlap(box, other_box, BOX_MARGIN):
                    continue
                volume = turned.common(other_shape).Volume
                if volume > params["tolerance_mm3"]:
                    collisions.append(
                        {
                            "position": value,
                            "moving": name,
                            "fixed": other,
                            "volume_mm3": round(volume, 4),
                        }
                    )
        if closest:
            distance, name, other = closest
            clearance.append(
                {
                    "position": value,
                    "distance_mm": round(distance, 4),
                    "moving": name,
                    "fixed": other,
                }
            )
    hit = sorted({c["position"] for c in collisions})
    return {
        "success": True,
        "clean": not collisions,
        "positions_checked": len(
            positions(params["start"], params["stop"], params["step"])
        ),
        "colliding_positions": hit,
        "collisions": collisions,
        "tightest": min(clearance, key=lambda c: c["distance_mm"], default=None),
        "clearance": clearance,
    }
