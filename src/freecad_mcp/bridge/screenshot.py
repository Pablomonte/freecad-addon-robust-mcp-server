"""Shared screenshot helpers for FreeCAD MCP bridge clients.

This module centralises the screenshot capture logic used by XML-RPC, socket,
and embedded bridge implementations so that the Python code sent to FreeCAD,
the view-angle normalisation, and the image validation stay in one place.
"""

from __future__ import annotations

import base64
import io
from typing import TYPE_CHECKING

from freecad_mcp.bridge.base import ExecutionResult, ScreenshotResult, ViewAngle

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

_VALID_VIEW_TYPES = frozenset(item.value for item in ViewAngle)


def coerce_view_angle(value: ViewAngle | str | None) -> ViewAngle:
    """Normalise a view-angle argument to a ``ViewAngle`` enum value.

    Accepts enum values, strings (case-insensitive), and ``None`` (defaults to
    isometric). Raises a descriptive ``ValueError`` for unsupported values.

    Args:
        value: The view angle supplied by the caller.

    Returns:
        The corresponding ``ViewAngle`` enum member.

    Raises:
        ValueError: If the value cannot be mapped to a known view angle.
    """
    if isinstance(value, ViewAngle):
        return value
    if value is None:
        return ViewAngle.ISOMETRIC

    raw = str(value).strip()
    # Map common lower-case variants to title-case, keeping the special-cased
    # "FitAll" spelling used by FreeCAD.
    normalised = raw.lower().title()
    if normalised == "Fitall":
        normalised = "FitAll"

    try:
        return ViewAngle(normalised)
    except ValueError as exc:
        valid = ", ".join(sorted(_VALID_VIEW_TYPES))
        msg = f"Invalid view angle {value!r}. Valid options: {valid}"
        raise ValueError(msg) from exc


def build_screenshot_code(
    *,
    view_angle: ViewAngle,
    width: int,
    height: int,
    doc_name: str | None,
    background: str = "Current",
) -> str:
    """Return the Python code that captures a PNG screenshot inside FreeCAD.

    The generated code frames the geometry with ``fitAll()``, flushes the render
    pipeline with ``updateGui()`` / ``redraw()`` / Qt event processing, captures
    the image, and restores the camera so the user's view is not moved.

    Args:
        view_angle: Normalised view angle to set before capture.
        width: Screenshot width in pixels.
        height: Screenshot height in pixels.
        doc_name: Document to capture, or ``None`` for the active document.
        background: Background mode passed to ``saveImage``. ``"Current"`` keeps
            the current theme; ``"White"`` produces a neutral background.

    Returns:
        Python source code to be executed in FreeCAD's interpreter.
    """
    return f"""
import base64
import os
import tempfile

# Ensure Qt event processing is available without failing on headless imports
QtCore = None
try:
    from PySide2 import QtCore
except Exception:
    try:
        from PySide6 import QtCore
    except Exception:
        pass

def _process_events():
    if QtCore is not None:
        try:
            QtCore.QCoreApplication.processEvents(
                QtCore.QEventLoop.ExcludeUserInputEvents
            )
        except Exception:
            pass

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")

if not FreeCAD.GuiUp:
    raise RuntimeError("GUI not available")

view = FreeCADGui.ActiveDocument.ActiveView
if view is None:
    raise ValueError("No active view")

# Use type() because View3DInventor has a broken __class__ attribute
view_class = type(view).__name__
if view_class not in ["View3DInventor", "View3DInventorPy"]:
    raise ValueError(f"Cannot capture screenshot from {{view_class}} view")

view_type = {view_angle.value!r}
if view_type == "FitAll":
    view.fitAll()
elif view_type == "Isometric":
    view.viewIsometric()
elif view_type == "Front":
    view.viewFront()
elif view_type == "Back":
    view.viewRear()
elif view_type == "Top":
    view.viewTop()
elif view_type == "Bottom":
    view.viewBottom()
elif view_type == "Left":
    view.viewLeft()
elif view_type == "Right":
    view.viewRight()

# Flush the render pipeline and frame the geometry before capturing.
FreeCADGui.updateGui()
_process_events()
_saved_camera = view.getCamera()
view.fitAll()
try:
    view.redraw()
except Exception:
    pass
FreeCADGui.updateGui()
_process_events()

with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
    temp_path = f.name

try:
    view.saveImage(temp_path, {width}, {height}, {background!r})

    # Restore camera so read-only screenshots do not move the user's view
    view.setCamera(_saved_camera)
    FreeCADGui.updateGui()
    _process_events()

    with open(temp_path, "rb") as f:
        image_data = base64.b64encode(f.read()).decode("utf-8")
finally:
    try:
        os.unlink(temp_path)
    except Exception:
        pass

_result_ = {{
    "success": True,
    "data": image_data,
    "format": "png",
    "width": {width},
    "height": {height},
}}
"""


def validate_screenshot_image(
    image_bytes: bytes,
    expected_width: int,
    expected_height: int,
    min_non_background_ratio: float = 0.005,
) -> tuple[int, int]:
    """Decode a PNG screenshot and verify it actually contains geometry.

    Args:
        image_bytes: Raw PNG bytes.
        expected_width: Expected image width.
        expected_height: Expected image height.
        min_non_background_ratio: Minimum fraction of pixels that must differ
            from the top-left (background) pixel for the image to be considered
            non-empty.

    Returns:
        The actual ``(width, height)`` tuple.

    Raises:
        ValueError: If decoding fails, dimensions mismatch, or too few pixels
            differ from the background.
    """
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required for screenshot validation") from exc

    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    actual_size = img.size
    if actual_size != (expected_width, expected_height):
        msg = (
            f"Unexpected screenshot size {actual_size}, "
            f"expected ({expected_width}, {expected_height})"
        )
        raise ValueError(msg)

    # Count pixels that differ from the top-left corner (background).
    # Pillow's return types vary across modes and stub versions; normalise
    # explicitly to keep mypy and runtime behaviour aligned.
    bg_pixel = img.getpixel((0, 0))
    if isinstance(bg_pixel, tuple) and len(bg_pixel) >= 3:
        bg_r, bg_g, bg_b = bg_pixel[:3]
    else:
        bg_r = bg_g = bg_b = 0

    total = expected_width * expected_height

    non_background = 0
    # get_flattened_data() yields R, G, B, R, G, B, ... for RGB images and
    # avoids the Pillow 14 deprecation of getdata().
    flattened = list(img.get_flattened_data())
    for i in range(0, len(flattened), 3):
        r, g, b = flattened[i], flattened[i + 1], flattened[i + 2]
        if (r, g, b) != (bg_r, bg_g, bg_b):
            non_background += 1

    ratio = non_background / total
    if ratio < min_non_background_ratio:
        msg = (
            f"Screenshot appears empty: only {ratio:.2%} of pixels differ "
            f"from the background (minimum {min_non_background_ratio:.2%})"
        )
        raise ValueError(msg)

    return actual_size


def parse_screenshot_result(
    result: ExecutionResult,
    *,
    view_angle: ViewAngle,
    width: int,
    height: int,
    validate: bool = True,
) -> ScreenshotResult:
    """Convert the execution result from FreeCAD into a ``ScreenshotResult``.

    Args:
        result: Result returned by ``bridge.execute_python``.
        view_angle: View angle used for the capture.
        width: Expected screenshot width.
        height: Expected screenshot height.
        validate: Whether to decode the PNG and verify it contains geometry.

    Returns:
        A populated ``ScreenshotResult`` on success, or an error result on
        failure.
    """
    if result.success and result.result:
        data = result.result.get("data", "")
        if validate:
            try:
                image_bytes = base64.b64decode(data)
                validate_screenshot_image(
                    image_bytes,
                    expected_width=width,
                    expected_height=height,
                )
            except Exception as exc:
                return ScreenshotResult(
                    success=False,
                    error=str(exc),
                    width=width,
                    height=height,
                    view_angle=view_angle,
                )
        return ScreenshotResult(
            success=True,
            data=data,
            format=result.result.get("format", "png"),
            width=result.result.get("width", width),
            height=result.result.get("height", height),
            view_angle=view_angle,
        )

    return ScreenshotResult(
        success=False,
        error=result.error_traceback or result.stderr or "Failed to capture screenshot",
        width=width,
        height=height,
        view_angle=view_angle,
    )


async def capture_screenshot_with_retry(
    execute_fn: Callable[[str], Awaitable[ExecutionResult]],
    *,
    view_angle: ViewAngle | str | None,
    width: int,
    height: int,
    doc_name: str | None,
    background: str = "Current",
    max_attempts: int = 2,
    retry_delay: float = 0.5,
) -> ScreenshotResult:
    """Build the screenshot code, execute it, and retry once if validation fails.

    This helper removes the retry boilerplate from each bridge implementation.

    Args:
        execute_fn: Async callable that executes Python code in FreeCAD and
            returns an ``ExecutionResult``.
        view_angle: Desired view angle.
        width: Expected image width.
        height: Expected image height.
        doc_name: Target document, or ``None`` for active document.
        background: Background mode passed to ``saveImage``.
        max_attempts: Maximum capture attempts (default 2).
        retry_delay: Seconds to wait between attempts.

    Returns:
        ``ScreenshotResult`` for the first successful attempt, or the last
        failure if all attempts fail.
    """
    import asyncio

    angle = coerce_view_angle(view_angle)
    code = build_screenshot_code(
        view_angle=angle,
        width=width,
        height=height,
        doc_name=doc_name,
        background=background,
    )

    last_result: ScreenshotResult | None = None
    for attempt in range(max_attempts):
        result = await execute_fn(code)
        last_result = parse_screenshot_result(
            result,
            view_angle=angle,
            width=width,
            height=height,
            validate=True,
        )
        if last_result.success:
            return last_result
        if attempt < max_attempts - 1:
            await asyncio.sleep(retry_delay)

    if last_result is None:
        # This should never happen because the loop executes at least once.
        return ScreenshotResult(
            success=False,
            error="Screenshot capture did not produce a result",
            width=width,
            height=height,
            view_angle=angle,
        )
    return last_result
