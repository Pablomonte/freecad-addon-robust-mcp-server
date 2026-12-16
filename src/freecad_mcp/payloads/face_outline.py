"""Read a flat face as 2D lines, arcs and holes, ready for a cutting DXF."""

import math
from itertools import pairwise

import FreeCAD as App
import Part

from freecad_mcp.payloads.common import find_document, world_shape

CURVE_STEP = 0.05  # mm of deflection for curves that are not arcs
PLANE = "Plane"


def pick_face(shape, number):
    """Return the requested flat face (1-based), or the largest one."""
    if number is not None:
        if not 1 <= number <= len(shape.Faces):
            raise ValueError(f"The object has faces 1 to {len(shape.Faces)}")
        face = shape.Faces[number - 1]
        if face.Surface.__class__.__name__ != PLANE:
            raise ValueError(f"Face{number} is not flat")
        return number, face
    flat = [
        (f.Area, -i, f)
        for i, f in enumerate(shape.Faces, start=1)
        if f.Surface.__class__.__name__ == PLANE
    ]
    if not flat:
        raise ValueError("The object has no flat face")
    _, index, face = max(flat, key=lambda t: (round(t[0], 6), t[1]))
    return -index, face


def face_axes(face):
    """Return the outward normal and the in-plane axes, X along a global axis."""
    u0, u1, v0, v1 = face.ParameterRange
    normal = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
    up = App.Vector(0, 0, 1) if abs(normal.z) < 0.9 else App.Vector(0, 1, 0)
    x_axis = up.cross(normal).normalize()
    return normal, x_axis, normal.cross(x_axis).normalize()


def hole_depth(solid, center, normal):
    """Return the depth of material-free space under a hole, None if through."""
    reach = solid.BoundBox.DiagonalLength * 2
    start = center + normal * 1e-3
    ray = Part.makeLine(start, center - normal * reach)
    hits = [v.Point for e in solid.common(ray).Edges for v in e.Vertexes]
    if not hits:
        return None
    return min((center - p).dot(normal) for p in hits)


def to_segments(edges, flat):
    """Turn edges into ``line`` and ``arc`` segments in face coordinates."""
    segments, approximated = [], 0
    for edge in edges:
        points = [edge.valueAt(edge.FirstParameter), edge.valueAt(edge.LastParameter)]
        if isinstance(edge.Curve, Part.Circle):
            center, radius = flat(edge.Curve.Center), edge.Curve.Radius
            if edge.isClosed():
                segments.append({"type": "circle", "center": center, "radius": radius})
                continue
            middle = flat(edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2))
            angle = [
                math.degrees(math.atan2(p[1] - center[1], p[0] - center[0])) % 360
                for p in (flat(points[0]), middle, flat(points[1]))
            ]
            # DXF arcs run counterclockwise
            if (angle[1] - angle[0]) % 360 > (angle[2] - angle[0]) % 360:
                angle.reverse()
            arc = {"type": "arc", "center": center, "radius": radius}
            segments.append({**arc, "start": angle[0], "end": angle[2]})
            continue
        if not isinstance(edge.Curve, (Part.Line, Part.LineSegment)):
            points = edge.discretize(Deflection=CURVE_STEP)
            approximated += 1
        flat_points = [flat(p) for p in points]
        for p, q in pairwise(flat_points):
            segments.append({"type": "line", "start": p, "end": q})
    return segments, approximated


def main(params):
    """Return the outline, openings and holes of the face, origin at its corner."""
    doc = find_document(params["doc_name"])
    obj = doc.getObject(params["object_name"])
    if obj is None:
        raise ValueError("Object not found: {}".format(params["object_name"]))
    shape = world_shape(obj)
    number, face = pick_face(shape, params["face_number"])
    normal, x_axis, y_axis = face_axes(face)
    vertices = [p for e in face.OuterWire.Edges for p in e.discretize(Number=32)]
    x0 = min(p.dot(x_axis) for p in vertices)
    y0 = min(p.dot(y_axis) for p in vertices)

    def flat(p):
        return (round(p.dot(x_axis) - x0, 6), round(p.dot(y_axis) - y0, 6))

    outline, approximated = to_segments(face.OuterWire.Edges, flat)
    openings, holes = [], []
    for wire in face.Wires:
        if wire.isSame(face.OuterWire):
            continue
        circles = [e.Curve for e in wire.Edges if isinstance(e.Curve, Part.Circle)]
        same = len(circles) == len(wire.Edges) and all(
            c.Center.distanceToPoint(circles[0].Center) < 1e-6
            and abs(c.Radius - circles[0].Radius) < 1e-6
            for c in circles
        )
        if same:
            depth = hole_depth(shape, circles[0].Center, normal)
            holes.append(
                {
                    "center": flat(circles[0].Center),
                    "diameter": round(circles[0].Radius * 2, 6),
                    "depth": None if depth is None else round(depth, 4),
                }
            )
            continue
        segments, curves = to_segments(wire.Edges, flat)
        approximated += curves
        openings.append(segments)
    return {
        "face": f"Face{number}",
        "label": obj.Label,
        "normal": [round(v, 6) for v in normal],
        "outline": outline,
        "openings": openings,
        "holes": sorted(holes, key=lambda h: (h["center"][0], h["center"][1])),
        "approximated_curves": approximated,
    }
