"""Helpers shared by every payload: which pieces, where they are, how big."""

import FreeCAD as App
import Part

CONTAINER_TYPES = ("App::Part", "App::DocumentObjectGroup", "App::LinkGroup")


def find_document(name):
    """Return the named document, or the active one."""
    doc = App.getDocument(name) if name else App.ActiveDocument
    if doc is None:
        raise ValueError("No document is open")
    return doc


def is_container(obj):
    """Tell groups apart from geometry. A PartDesign Body counts as geometry."""
    return obj.TypeId.startswith(CONTAINER_TYPES)


def local_shape(obj):
    """Return the shape in the coordinates of the object's parent, or None."""
    if obj.TypeId.startswith("App::Link"):
        shape = Part.getShape(obj)
    else:
        shape = getattr(obj, "Shape", None)
    if shape is None or not hasattr(shape, "isNull") or shape.isNull():
        return None
    return shape


def world_shape(obj):
    """Return a copy of the shape in global coordinates.

    ``obj.Shape`` carries only the object's own Placement: the moves and turns
    of the App::Part groups above it are missing. Replacing the Placement by the
    global one would apply the local one twice for some shapes, so the parents'
    contribution is isolated and put in front.
    """
    shape = local_shape(obj).copy()
    parents = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
    shape.Placement = parents.multiply(shape.Placement)
    return shape


def exact_box(shape):
    """Return (xmin, ymin, zmin, xmax, ymax, zmax) from the real geometry.

    ``Shape.BoundBox`` comes from the display mesh when there is one (a file
    saved from the GUI), and a Ø8 shaft measures 7.94.
    """
    b = shape.optimalBoundingBox(False, False)
    return (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)


def boxes_overlap(a, b, pad=-1e-6):
    """Tell whether two boxes share volume. ``pad`` grows them (or shrinks)."""
    return all(a[i] - pad < b[i + 3] and b[i] - pad < a[i + 3] for i in range(3))


def solid_leaves(doc, names=None, exclude=()):
    """Return the pieces with solids: ``names`` (groups open up) or all of them.

    Without names, operands consumed by another feature (the two halves of a
    boolean, the features inside a Body) are left out: only results count.
    """
    if names:
        found, stack = [], []
        for name in names:
            obj = doc.getObject(name)
            if obj is None:
                raise ValueError(f"Object not found: {name}")
            stack.append(obj)
        while stack:
            obj = stack.pop()
            if is_container(obj):
                stack.extend(obj.Group)
            elif obj.Name not in found:
                found.append(obj.Name)
    else:
        found = [
            o.Name
            for o in doc.Objects
            if not is_container(o)
            and not any(
                not is_container(p) and local_shape(p) is not None for p in o.InList
            )
        ]
    skipped = set()
    for name in exclude or ():
        obj = doc.getObject(name)
        if obj is None:
            raise ValueError(f"Object to exclude not found: {name}")
        skipped.update(o.Name for o in solid_leaves(doc, [name])) if is_container(
            obj
        ) else skipped.add(name)
    leaves = []
    for obj in doc.Objects:  # document order
        if obj.Name in found and obj.Name not in skipped:
            shape = local_shape(obj)
            if shape is not None and shape.Solids:
                leaves.append(obj)
    return leaves


def component_of(obj):
    """Return the name of the group that holds the object, or its own name."""
    for parent in obj.InList:
        if is_container(parent):
            return parent.Name
    return obj.Name


def object_color(obj):
    """Return the (r, g, b) display color, or None without GUI."""
    view = getattr(obj, "ViewObject", None)
    color = getattr(view, "ShapeColor", None) if view is not None else None
    return tuple(round(c, 4) for c in color[:3]) if color else None
