"""Draw primitives in paper millimetres with matplotlib."""

from typing import Any

MM_PER_INCH = 25.4
POINTS_PER_MM = 72 / MM_PER_INCH
FONT = "DejaVu Sans"  # ships with matplotlib: same drawing on every machine


def load_matplotlib() -> Any:
    """Return pyplot with a backend that needs no screen.

    Raises:
        ImportError: If matplotlib is missing, saying how to install it.
    """
    try:
        import matplotlib as mpl
    except ImportError as e:
        msg = 'Drawings need matplotlib: pip install "freecad-robust-mcp[fabrication]"'
        raise ImportError(msg) from e
    mpl.use("Agg")
    # Dash lengths in points, not in multiples of the line width
    mpl.rcParams["lines.scale_dashes"] = False
    import matplotlib.pyplot as plt

    return plt


def page(width: float, height: float, x0: float = 0.0, y0: float = 0.0) -> Any:
    """Return a figure and axes where one data unit is one printed millimetre.

    Args:
        width: Paper width.
        height: Paper height.
        x0: Data coordinate of the left edge.
        y0: Data coordinate of the bottom edge.
    """
    plt = load_matplotlib()
    figure = plt.figure(figsize=(width / MM_PER_INCH, height / MM_PER_INCH))
    axes = figure.add_axes([0, 0, 1, 1])
    axes.set_xlim(x0, x0 + width)
    axes.set_ylim(y0, y0 + height)
    axes.set_aspect("equal")
    axes.axis("off")
    return figure, axes


def draw(axes: Any, item: dict[str, Any]) -> None:
    """Draw one primitive: line, circle, arc, fill or text."""
    from matplotlib.patches import Arc, Circle, Polygon

    kind = item["kind"]
    if kind == "text":
        axes.text(
            *item["at"],
            item["text"],
            fontsize=item["size"],
            ha=item["ha"],
            va=item["va"],
            rotation=item["rotation"],
            rotation_mode="anchor",
            fontweight="bold" if item["bold"] else "normal",
            family=FONT,
        )
        return
    if kind == "fill":
        axes.add_patch(
            Polygon(item["points"], closed=True, fc=item["color"], ec="none")
        )
        return
    dash = item["dash"]
    style: Any = (0, tuple(d * POINTS_PER_MM for d in dash)) if dash else "-"
    stroke = {"lw": item["width"] * POINTS_PER_MM, "ls": style}
    color = item.get("color", "k")
    if kind == "line":
        (xa, ya), (xb, yb) = item["points"]
        axes.plot([xa, xb], [ya, yb], color=color, solid_capstyle="butt", **stroke)
        return
    r = item["radius"]
    if kind == "circle":
        axes.add_patch(Circle(item["center"], r, fill=False, ec=color, **stroke))
    else:
        start, end = item["angles"]
        axes.add_patch(
            Arc(
                item["center"],
                2 * r,
                2 * r,
                theta1=start,
                theta2=end,
                ec=color,
                **stroke,
            )
        )
