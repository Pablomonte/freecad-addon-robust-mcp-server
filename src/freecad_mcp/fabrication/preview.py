"""Draw a DXF as PNG: looking at it finds what an entity count does not."""

from pathlib import Path

from freecad_mcp.fabrication._figure import draw, load_matplotlib, page
from freecad_mcp.fabrication.dxf import bounding_box, layer_color, read_dxf

_ACI = {1: "#d62728", 2: "#b8860b", 3: "#2a8a3e", 4: "#1f8aa8", 5: "#1f4fd6"}
_ACI |= {6: "#b01fb0", 7: "#111111", 8: "#777777", 30: "#e07b1a"}
_PAPER_WIDTH = 260.0  # mm
_MAX_HEIGHT = 400.0
_MARGIN = 0.04


def preview_dxf(
    dxf_path: str | Path, png_path: str | Path, dpi: int = 130
) -> tuple[int, int]:
    """Draw the lines, arcs, circles and texts of a DXF, colored by layer.

    Args:
        dxf_path: File to draw.
        png_path: Image to write.
        dpi: Resolution.

    Returns:
        Width and height of the image, in pixels.
    """
    entities, _, _ = read_dxf(dxf_path)
    box = bounding_box(entities)
    if box is None:
        raise ValueError(f"{Path(dxf_path).name} has nothing to draw")
    x0, y0, x1, y1 = box
    texts = [e for e in entities if e.kind == "text"]
    y0 = min([y0, *(e.points[0][1] - e.radius for e in texts)])
    span = max(x1 - x0, y1 - y0, 1.0)
    pad = span * _MARGIN
    width, height = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    scale = min(_PAPER_WIDTH / width, _MAX_HEIGHT / height)
    figure, axes = page(width * scale, height * scale)
    axes.set_xlim(x0 - pad, x1 + pad)
    axes.set_ylim(y0 - pad, y1 + pad)
    for e in entities:
        color = _ACI.get(layer_color(e.layer), "#111111")
        base = {"dash": None, "width": 0.25, "color": color}
        if e.kind == "line":
            draw(axes, {"kind": "line", "points": e.points, **base})
        elif e.kind == "text":
            axes.text(
                *e.points[0],
                e.text,
                # A CAD text height is that of the capitals, 0.73 of the font size
                fontsize=e.radius * scale * 72 / 25.4 / 0.73,
                ha=e.align,
                va="baseline",
                rotation=e.angles[0],
                rotation_mode="anchor",
                color=color,
            )
        else:
            item = {"kind": e.kind, "center": e.points[0], "radius": e.radius}
            draw(axes, {**item, "angles": e.angles, **base})
    Path(png_path).parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(png_path, dpi=dpi, facecolor="white")
    size = figure.get_size_inches() * dpi
    load_matplotlib().close(figure)
    return int(size[0]), int(size[1])
