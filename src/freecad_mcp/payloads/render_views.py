"""Documentation renders: chosen pieces only, framed, cropped, repeatable."""

import hashlib
import json
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
from pivy import coin  # noqa: F401 - getCameraNode() fails unless it is loaded

from freecad_mcp.payloads.common import (
    exact_box,
    find_document,
    is_container,
    solid_leaves,
    world_shape,
)

VIEW_METHODS = {
    "isometric": "viewIsometric",
    "isometric_below": "viewIsometric",
    "front": "viewFront",
    "back": "viewRear",
    "left": "viewLeft",
    "right": "viewRight",
    "top": "viewTop",
    "bottom": "viewBottom",
}
FRAME_MARGIN = 1.04
CROP_MARGIN = 30  # px
ISO_TURN = 70.5288  # degrees between the isometric views from above and below


def seen_from_below(rotation):
    """Turn an isometric orientation to look from below, keeping Z up."""
    for sign in (1, -1):
        turn = App.Rotation(App.Vector(1, 0, 0), sign * ISO_TURN)
        candidate = rotation.multiply(turn)
        looks_up = candidate.multVec(App.Vector(0, 0, -1)).z > 0
        z_is_up = candidate.multVec(App.Vector(0, 1, 0)).z > 0
        if looks_up and z_is_up:
            return candidate
    return rotation


def frame(view, boxes):
    """Frame only the given boxes: ``fitAll`` also counts hidden objects."""
    rotation = view.getCameraOrientation()
    axes = [
        rotation.multVec(App.Vector(*v)) for v in ((1, 0, 0), (0, 1, 0), (0, 0, -1))
    ]
    corners = [
        App.Vector(b[i], b[j], b[k])
        for b in boxes
        for i in (0, 3)
        for j in (1, 4)
        for k in (2, 5)
    ]
    spans = []
    for axis in axes:
        values = [c.dot(axis) for c in corners]
        spans.append((min(values), max(values)))
    (u0, u1), (v0, v1), (w0, w1) = spans
    center = (
        axes[0] * ((u0 + u1) / 2) + axes[1] * ((v0 + v1) / 2) + axes[2] * (w0 - 1000)
    )
    width, height = view.getSize()
    aspect = width / height
    du, dv = u1 - u0, v1 - v0
    camera = view.getCameraNode()
    camera.position.setValue(center.x, center.y, center.z)
    # Coin applies the camera height to the shorter side of the image
    size = max(dv, du / aspect) if aspect >= 1 else max(du, dv * aspect)
    camera.height.setValue(max(size, 1e-3) * FRAME_MARGIN)
    camera.nearDistance.setValue(1)
    camera.farDistance.setValue(w1 - w0 + 2000)


def crop(path):
    """Trim the empty border. Raise if the image is empty."""
    import numpy as np
    from PySide import QtGui

    image = QtGui.QImage(path).convertToFormat(QtGui.QImage.Format_RGBA8888)
    width, height, stride = image.width(), image.height(), image.bytesPerLine()
    data = np.frombuffer(image.constBits(), np.uint8, stride * height)
    pixels = data.reshape(height, stride)[:, : width * 4].reshape(height, width, 4)
    ys, xs = np.nonzero((pixels != pixels[0, 0]).any(axis=2))
    if len(xs) == 0:
        raise RuntimeError(f"Empty render: {path}")
    x0, y0 = max(0, int(xs.min()) - CROP_MARGIN), max(0, int(ys.min()) - CROP_MARGIN)
    x1 = min(width, int(xs.max()) + CROP_MARGIN + 1)
    y1 = min(height, int(ys.max()) + CROP_MARGIN + 1)
    image.copy(x0, y0, x1 - x0, y1 - y0).save(path)
    return x1 - x0, y1 - y0


class ViewState:
    """What the renders change in the document's display, to put it back."""

    def __init__(self, doc, view):
        self.view = view
        self.gui_doc = Gui.getDocument(doc.Name)
        self.modified = self.gui_doc.Modified
        self.camera = view.getCamera()
        self.camera_type = view.getCameraType()
        self.animated = view.isAnimationEnabled()
        self.size = Gui.getMainWindow().size()
        self.visibility = [
            (o, o.ViewObject.Visibility) for o in doc.Objects if o.ViewObject
        ]
        self.colors = []

    def paint(self, obj, color):
        """Color an object, remembering the original."""
        appearance = obj.ViewObject.ShapeAppearance
        self.colors.append((obj, appearance))
        obj.ViewObject.ShapeColor = tuple(color)

    def restore(self):
        """Leave the display as it was."""
        for obj, visible in self.visibility:
            obj.ViewObject.Visibility = visible
        for obj, appearance in self.colors:
            obj.ViewObject.ShapeAppearance = appearance
        self.view.setCameraType(self.camera_type)
        self.view.setCamera(self.camera)
        self.view.setAnimationEnabled(self.animated)
        Gui.getMainWindow().resize(self.size)
        Gui.updateGui()
        # Colors and visibility count as changes: do not ask to save for them
        self.gui_doc.Modified = self.modified


def render(view, spec, boxes, params):
    """Save one view and return its file name and size."""
    width, height = spec.get("size") or params["size"]
    direction = spec.get("direction", "isometric")
    getattr(view, VIEW_METHODS[direction])()
    if direction == "isometric_below":
        view.setCameraOrientation(seen_from_below(view.getCameraOrientation()))
    Gui.updateGui()
    frame(view, boxes)
    Gui.updateGui()
    # The window may not reach the requested size (small screens): keep the
    # viewer's real proportion or the framing is distorted.
    real_width, real_height = view.getSize()
    scale = max(width / real_width, height / real_height)
    width, height = int(real_width * scale), int(real_height * scale)
    path = str(Path(params["output_dir"]) / (spec["name"] + ".png"))
    view.saveImage(path, width, height, params["background"])
    if params["crop"]:
        width, height = crop(path)
    return {"file": Path(path).name, "width": width, "height": height}


def main(params):
    """Render every view and write ``views.json`` next to the images."""
    if not App.GuiUp:
        return {"success": False, "error": "GUI not available - renders need a 3D view"}
    unknown = {v.get("direction", "isometric") for v in params["views"]} - set(
        VIEW_METHODS
    )
    if unknown:
        raise ValueError("Unknown directions: {}".format(", ".join(sorted(unknown))))
    doc = find_document(params["doc_name"])
    Path(params["output_dir"]).mkdir(parents=True, exist_ok=True)
    App.setActiveDocument(doc.Name)
    Gui.ActiveDocument = Gui.getDocument(doc.Name)
    view = Gui.ActiveDocument.ActiveView
    if not hasattr(view, "getCameraNode"):
        raise ValueError(f"The active view of {doc.Name} is not a 3D view")

    leaves = solid_leaves(doc)
    boxes = {o.Name: exact_box(world_shape(o)) for o in leaves}
    state = ViewState(doc, view)
    images = []
    Gui.Selection.clearSelection()
    try:
        view.setCameraType("Orthographic")
        # Animated view changes do not finish before the image is saved
        view.setAnimationEnabled(False)
        for obj in doc.Objects:
            if obj.ViewObject:
                obj.ViewObject.Visibility = is_container(obj)
        for prefix, color in params["colors"].items():
            for obj in leaves:
                if obj.Name.startswith(prefix):
                    state.paint(obj, color)
        for spec in params["views"]:
            shown = solid_leaves(doc, spec.get("objects"), spec.get("exclude") or ())
            if not shown:
                raise ValueError("The view {} has no pieces".format(spec["name"]))
            names = {o.Name for o in shown}
            for obj in {o.Name: o for o in [*leaves, *shown]}.values():
                obj.ViewObject.Visibility = obj.Name in names
            frames = [boxes.get(o.Name) or exact_box(world_shape(o)) for o in shown]
            image = render(view, spec, frames, params)
            image["direction"] = spec.get("direction", "isometric")
            image["objects"] = spec.get("objects")
            image["exclude"] = spec.get("exclude") or []
            images.append(image)
    finally:
        state.restore()

    source = Path(doc.FileName) if doc.FileName else None
    digest = hashlib.sha256(source.read_bytes()).hexdigest() if source else None
    record = {
        "source": source.name if source else None,
        "source_sha256": digest,
        "views": images,
    }
    (Path(params["output_dir"]) / "views.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"success": True, "output_dir": params["output_dir"], **record}
