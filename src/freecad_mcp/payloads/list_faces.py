"""Describe the faces of an object, and optionally send its shape as BREP."""

from freecad_mcp.payloads.common import find_document, world_shape


def rounded(vector):
    """Return a vector as a list without noise."""
    return [round(c, 4) + 0.0 for c in vector]


def describe_face(number, face):
    """Return what tells a face apart from the others."""
    u0, u1, v0, v1 = face.ParameterRange
    kind = face.Surface.__class__.__name__
    info = {
        "face": f"Face{number}",
        "type": kind,
        "area_mm2": round(face.Area, 4),
        "center": rounded(face.CenterOfMass),
    }
    if kind == "Plane":
        info["normal"] = rounded(face.normalAt((u0 + u1) / 2, (v0 + v1) / 2))
    elif kind == "Cylinder":
        info["diameter"] = round(face.Surface.Radius * 2, 4)
        info["axis"] = rounded(face.Surface.Axis)
        middle = face.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
        normal = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
        along = face.Surface.Axis * (middle - face.Surface.Center).dot(
            face.Surface.Axis
        )
        from_axis = middle - face.Surface.Center - along
        info["is_hole"] = from_axis.dot(normal) < 0
    return info


def main(params):
    """Return the faces in global coordinates, numbered as in FreeCAD."""
    doc = find_document(params["doc_name"])
    obj = doc.getObject(params["object_name"])
    if obj is None:
        raise ValueError("Object not found: {}".format(params["object_name"]))
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or not shape.Faces:
        raise ValueError(f"{obj.Name} has no faces")
    shape = world_shape(obj)
    result = {
        "object": obj.Name,
        "label": obj.Label,
        "solid_count": len(shape.Solids),
        "volume_mm3": shape.Volume,
        "area_mm2": shape.Area,
        "diagonal_mm": shape.BoundBox.DiagonalLength,
        "faces": [describe_face(i, f) for i, f in enumerate(shape.Faces, start=1)],
    }
    if params.get("with_brep"):
        if len(shape.Solids) != 1:
            raise ValueError(
                f"{obj.Name} has {len(shape.Solids)} solids and the analysis needs "
                "one. Fuse the pieces that work together, or analyze them one by one."
            )
        if not shape.isValid():
            raise ValueError(f"{obj.Name} has invalid geometry: use validate_object")
        result["brep"] = shape.exportBrepToString()
    return result
