"""Utility functions for FreeCAD MCP tools.

This module provides shared utilities for tool implementations,
including transaction wrapping for undo support.
"""

import textwrap


def wrap_with_transaction(
    code: str,
    transaction_name: str,
    doc_expr: str = "FreeCAD.ActiveDocument",
) -> str:
    """Wrap Python code with FreeCAD transaction for undo support.

    FreeCAD transactions enable undo/redo functionality. All modifying
    operations should be wrapped in transactions so users can easily
    undo changes if something goes wrong.

    Args:
        code: The Python code to wrap. Should set `_result_` for return value.
        transaction_name: Human-readable name for the transaction (shown in undo menu).
        doc_expr: Expression to get the document. Defaults to "FreeCAD.ActiveDocument".

    Returns:
        Code string wrapped with transaction open/commit/abort handling.

    Raises:
        Exception: Re-raises any exception from the wrapped code after aborting
            the transaction. The original traceback is preserved.

    Example:
        >>> code = '''
        ... box = doc.addObject("Part::Box", "MyBox")
        ... box.Length = 10
        ... _result_ = {"name": box.Name}
        ... '''
        >>> wrapped = wrap_with_transaction(code, "Create Box")
    """
    # Indent the original code for the try block
    indented_code = textwrap.indent(code.strip(), "    ")

    return f"""_txn_doc = {doc_expr}
if _txn_doc is not None:
    _txn_doc.openTransaction({transaction_name!r})
try:
{indented_code}
    if _txn_doc is not None:
        _txn_doc.commitTransaction()
except Exception:
    if _txn_doc is not None:
        _txn_doc.abortTransaction()
    raise
"""


# FreeCAD does not raise when a feature cannot be computed: `recompute` marks it as
# invalid and goes on. Goes before the code of a tool, which calls `_check_feature`
# after `recompute` and before `commitTransaction`, so the failure is rolled back.
FEATURE_CHECK_CODE = '''
def _reject_feature(feature, message):
    """Raise, after removing the feature if there is no transaction to roll back."""
    doc = feature.Document
    if not doc.UndoMode:  # Undo is off in headless mode: aborting does nothing
        body = feature.getParentGeoFeatureGroup()
        if body is not None and body.TypeId == "PartDesign::Body":
            body.removeObject(feature)  # Also moves the tip of the Body back
        doc.removeObject(feature.Name)
        doc.recompute()
    raise ValueError(message)

def _check_feature(feature, cuts=False):
    """Raise if the feature has no usable shape; otherwise return its measures."""
    shape = getattr(feature, "Shape", None)
    if not feature.isValid() or shape is None or shape.isNull() or not shape.Faces:
        status = feature.getStatusString().rstrip(".")
        if feature.isValid():
            status = "the result is empty"
        base = getattr(feature, "BaseFeature", None)
        if base is not None and (not base.isValid() or base.Shape.isNull()):
            hint = (
                f"The previous feature {base.Name!r} is broken "
                f"({base.getStatusString()}): delete it and create it again first."
            )
        elif "ire is not closed" in status or "face" in status.lower():
            hint = (
                "Every outline of the sketch must be closed, without loose lines and "
                "without outlines that cross, touch or repeat each other. Delete the "
                "sketch and draw it again, with one sketch for each pad or pocket."
            )
        else:
            hint = "Check its dimensions, and the sketch or edges it uses."
        _reject_feature(
            feature,
            f"{feature.Name} could not be computed, so it was not created. "
            f"FreeCAD says: {status}. {hint}",
        )
    if cuts:
        base = getattr(feature, "BaseFeature", None)
        if base is not None and abs(base.Shape.Volume - shape.Volume) < 1e-6:
            _reject_feature(
                feature,
                f"{feature.Name} removed no material, so it was not created. The cut "
                "goes away from the solid or the sketch is outside it: change "
                "`reversed`, or the position of the sketch.",
            )
    box = shape.BoundBox
    return {
        "volume": round(shape.Volume, 3),
        "solids": len(shape.Solids),
        "bounding_box": {
            "min": [round(v, 3) for v in (box.XMin, box.YMin, box.ZMin)],
            "max": [round(v, 3) for v in (box.XMax, box.YMax, box.ZMax)],
        },
    }
'''


# FreeCAD numbers the axes and planes of each Body (`X_Axis001`), so their names only
# work for the first one. Their role is the same in every Body.
ORIGIN_CODE = '''
def _origin(body, role):
    """Return the axis, plane or point of the origin of a Body."""
    for feature in body.Origin.OriginFeatures:
        if role in (getattr(feature, "Role", None), feature.Name):
            return feature
    if role == "Point":
        return body.Origin
    raise ValueError(f"The origin of {body.Name!r} has no {role!r}")
'''
