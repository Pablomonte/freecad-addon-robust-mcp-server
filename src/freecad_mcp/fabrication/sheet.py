"""Workshop drawings: sheets in paper millimetres and views at scale.

`Sheet` is the paper, with frame and title block; `View` maps model
coordinates to it at the scale of the sheet. Both only collect primitives, so a
drawing can be checked or clipped before writing the PDF.

Example:
    >>> sheet = Sheet("AB-01", "Side panel", "MDF 18", "2", scale=5)
    >>> view = View(sheet, 60, 60)
    >>> view.rectangle((0, 0), (500, 900), width="outline")
    >>> view.hole((40, 100), 8, tag="T1")
    >>> view.dimension((0, 0), (500, 0), "h", -12)
    >>> view.ordinates("v", 0, [(40, 100), (40, 800)], at=50, side=-1)
    >>> sheet.save("AB-01_side-panel.pdf")
"""

import math
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from freecad_mcp.fabrication._figure import (
    POINTS_PER_MM,
    draw,
    load_matplotlib,
    page,
)
from freecad_mcp.fabrication.dxf import DECIMAL_MARK, Point, format_number
from freecad_mcp.fabrication.layout import spread, spread_avoiding

PAPER = {
    "A4": (297.0, 210.0),
    "A4V": (210.0, 297.0),
    "A3": (420.0, 297.0),
    "A3V": (297.0, 420.0),
}
WIDTHS = {"outline": 0.5, "thin": 0.25, "dimension": 0.18}
DASHES = {"solid": None, "hidden": (3.0, 1.5), "axis": (8.0, 1.5, 1.5, 1.5)}
BORDER = 10.0
ARROW = (2.2, 0.42)  # length and half width
MIN_INSIDE = 7.0  # shorter dimensions get their arrows outside
TITLES = {
    "en": ("code", "title", "material", "qty.", "scale", "revision and date"),
    "es": ("código", "título", "material", "cant.", "escala", "revisión y fecha"),
}
UNITS_NOTE = {"en": "Dimensions in mm", "es": "Cotas en mm"}
_CELL_WIDTHS = (36.0, 80.0, 34.0, 14.0, 16.0, 32.0)
_ALIGN = {"l": "left", "c": "center", "r": "right"}


class Sheet:
    """A drawing sheet. Everything is in paper millimetres from its lower left."""

    def __init__(
        self,
        code: str,
        title: str,
        material: str = "",
        quantity: str = "",
        scale: float = 1.0,
        paper: str = "A3",
        revision: str = "",
        language: str = "en",
        decimals: int = 1,
    ) -> None:
        """Create the sheet with its frame and title block.

        Args:
            code: Drawing code. Give a detail at another scale its own sheet
                (``AB-01 H2``): one scale per sheet.
            title: Name of the part or assembly.
            material: Material and thickness.
            quantity: Pieces per unit.
            scale: 5 means 1:5.
            paper: A4, A3, or A4V and A3V for portrait.
            revision: Revision and date. Pass a fixed date to regenerate a
                sheet without changing the file.
            language: ``en`` or ``es``.
            decimals: Decimals of the dimensions.
        """
        self.code, self.title, self.scale = code, title, scale
        self.width, self.height = PAPER[paper]
        self.language, self.decimals = language, decimals
        self.items: list[dict[str, Any]] = []
        w, h = self.width - 2 * BORDER, self.height - 2 * BORDER
        self.rectangle((BORDER, BORDER), (w, h), "outline")
        values = (code, title, material, quantity, f"1:{scale:g}", revision)
        self._title_block(values)

    def _title_block(self, values: Sequence[str]) -> None:
        x = self.width - BORDER - sum(_CELL_WIDTHS)
        self.text((x, BORDER + 11), UNITS_NOTE[self.language], 7)
        cells = zip(_CELL_WIDTHS, TITLES[self.language], values, strict=True)
        for i, (w, label, value) in enumerate(cells):
            self.rectangle((x, BORDER), (w, 9), "thin")
            self.text((x + 1, BORDER + 8), label, 3.6, va="top")
            bold = i < 2
            self.text((x + w / 2, BORDER + 2.6), value, 7, ha="center", bold=bold)
            x += w

    # Primitives ----------------------------------------------------------------

    def line(
        self, start: Point, end: Point, width: str = "thin", dash: str = "solid"
    ) -> None:
        """Add a line. See `WIDTHS` and `DASHES` for the styles."""
        stroke = {"width": WIDTHS[width], "dash": DASHES[dash]}
        self.items.append({"kind": "line", "points": (start, end), **stroke})

    def polyline(
        self, points: Sequence[Point], closed: bool = True, **style: str
    ) -> None:
        """Add connected lines."""
        ends = [*points[1:], points[0]] if closed else points[1:]
        for start, end in zip(points, ends, strict=False):
            self.line(start, end, **style)

    def rectangle(self, corner: Point, size: Point, width: str = "thin") -> None:
        """Add a rectangle."""
        (x, y), (w, h) = corner, size
        self.polyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], width=width)

    def circle(
        self, center: Point, radius: float, width: str = "thin", dash: str = "solid"
    ) -> None:
        """Add a circle."""
        stroke = {"width": WIDTHS[width], "dash": DASHES[dash]}
        self.items.append(
            {"kind": "circle", "center": center, "radius": radius, **stroke}
        )

    def arc(
        self,
        center: Point,
        radius: float,
        start: float,
        end: float,
        width: str = "thin",
    ) -> None:
        """Add an arc, counterclockwise, in degrees."""
        stroke = {"width": WIDTHS[width], "dash": None}
        item = {"kind": "arc", "center": center, "radius": radius}
        self.items.append({**item, "angles": (start, end), **stroke})

    def fill(self, points: Sequence[Point], gray: float = 0.82) -> None:
        """Fill a polygon: 0 is black, 1 white."""
        self.items.append({"kind": "fill", "points": points, "color": (gray,) * 3})

    def text(
        self,
        at: Point,
        content: str,
        size: float = 6.5,
        ha: str = "left",
        va: str = "baseline",
        rotation: float = 0,
        bold: bool = False,
    ) -> None:
        """Add a text, size in points."""
        item = {"kind": "text", "at": at, "text": content, "size": size, "ha": ha}
        self.items.append({**item, "va": va, "rotation": rotation, "bold": bold})

    def number(self, value: float) -> str:
        """Return a dimension in the language of the sheet."""
        return format_number(value, self.decimals, DECIMAL_MARK[self.language])

    def arrow(self, tip: Point, direction: Point) -> None:
        """Add an arrowhead that points against `direction`, a unit vector."""
        (x, y), (dx, dy), (length, half) = tip, direction, ARROW
        bx, by = x + dx * length, y + dy * length
        self.fill(
            [tip, (bx - dy * half, by + dx * half), (bx + dy * half, by - dx * half)], 0
        )

    # Annotations ---------------------------------------------------------------

    def balloon(
        self, at: Point, target: Point, number: object, via: Point | None = None
    ) -> None:
        """Add a part number in a circle, with a line to the part."""
        radius = 3.0
        toward = via or target
        distance = math.dist(at, toward) or 1.0
        start = (
            at[0] + (toward[0] - at[0]) * radius / distance,
            at[1] + (toward[1] - at[1]) * radius / distance,
        )
        self.circle(at, radius)
        for a, b in [(start, via), (via, target)] if via else [(start, target)]:
            self.line(a, b, "dimension")  # type: ignore[arg-type]
        self.circle(target, 0.45, "outline")
        self.text(at, str(number), 7, ha="center", va="center", bold=True)

    def balloon_column(
        self,
        x: float,
        parts: Iterable[tuple[object, Point]],
        gap: float = 8.0,
        avoid: Iterable[float] = (),
        knee: float | None = None,
    ) -> None:
        """Align balloons in a column, each at the height of its part.

        Lines come out horizontal and never cross; crowded balloons are spread
        keeping their order.

        Args:
            x: Column position.
            parts: (number, point on the part) pairs.
            gap: Minimum distance between balloons.
            avoid: Heights of the dimension figures in the way.
            knee: X where the line stops being horizontal, to pass between
                those figures.
        """
        rows = sorted(parts, key=lambda p: p[1][1])
        heights = spread_avoiding([p[1][1] for p in rows], gap, avoid)
        for (number, target), y in zip(rows, heights, strict=True):
            bent = knee is not None and abs(y - target[1]) > 0.05
            self.balloon((x, y), target, number, (knee, y) if bent else None)  # type: ignore[arg-type]

    def balloon_row(
        self, y: float, parts: Iterable[tuple[object, Point]], gap: float = 8.0
    ) -> None:
        """Align balloons in a row, each above or below its part."""
        columns = sorted(parts, key=lambda p: p[1][0])
        places = spread([p[1][0] for p in columns], gap)
        for (number, target), x in zip(columns, places, strict=True):
            self.balloon((x, y), target, number)

    def table(
        self,
        at: Point,
        columns: Sequence[tuple[float, str]],
        header: Sequence[str],
        rows: Sequence[Sequence[object]],
        row_height: float = 4.4,
        size: float = 6.0,
    ) -> float:
        """Add a table with its upper left corner at `at`.

        Args:
            at: Upper left corner.
            columns: (width, alignment) pairs; alignment is l, c or r.
            header: Column titles.
            rows: Cells.
            row_height: Height of each row.
            size: Text size in points.

        Returns:
            The height of its lower edge, to place what comes next.
        """
        x0, top = at
        total = sum(w for w, _ in columns)
        bottom = top - row_height * (len(rows) + 1)
        for i in range(len(rows) + 2):
            y = top - row_height * i
            width = "outline" if i in (0, 1, len(rows) + 1) else "thin"
            self.line((x0, y), (x0 + total, y), width)
        x = x0
        for w, _ in [*columns, (0.0, "")]:
            self.line((x, top), (x, bottom))
            x += w
        for i, row in enumerate([header, *rows]):
            x = x0
            for (w, align), cell in zip(columns, row, strict=True):
                inset = {"l": 1.2, "c": w / 2, "r": w - 1.2}[align]
                at_cell = (x + inset, top - row_height * (i + 0.5))
                ha = _ALIGN[align]
                self.text(at_cell, str(cell), size, ha, "center", bold=i == 0)
                x += w
        return bottom

    def save(self, path: str | Path) -> None:
        """Write the PDF. Fills go first so that nothing is hidden under them."""
        figure, axes = page(self.width, self.height)
        for item in sorted(self.items, key=lambda i: i["kind"] != "fill"):
            draw(axes, item)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, metadata={"CreationDate": None})
        load_matplotlib().close(figure)


class View:
    """A view of the model on a sheet, at the sheet's scale."""

    def __init__(
        self,
        sheet: Sheet,
        x: float,
        y: float,
        flip_x: bool = False,
        flip_y: bool = False,
    ) -> None:
        """Place the view.

        Args:
            sheet: Where it is drawn.
            x: Paper position of the model's origin.
            y: Paper position of the model's origin.
            flip_x: Model X grows to the left, for the view of the other side.
            flip_y: Model Y grows downwards.
        """
        self.sheet, self.x, self.y = sheet, x, y
        self.kx = (-1 if flip_x else 1) / sheet.scale
        self.ky = (-1 if flip_y else 1) / sheet.scale

    def paper(self, point: Point) -> Point:
        """Return the paper position of a model point."""
        return (self.x + point[0] * self.kx, self.y + point[1] * self.ky)

    def line(self, start: Point, end: Point, **style: str) -> None:
        """Add a line in model coordinates."""
        self.sheet.line(self.paper(start), self.paper(end), **style)

    def polyline(
        self, points: Sequence[Point], closed: bool = True, **style: str
    ) -> None:
        """Add connected lines in model coordinates."""
        self.sheet.polyline([self.paper(p) for p in points], closed, **style)

    def rectangle(self, corner: Point, size: Point, **style: str) -> None:
        """Add a rectangle in model coordinates."""
        (x, y), (w, h) = corner, size
        points = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        self.polyline(points, closed=True, **style)

    def hole(
        self, center: Point, diameter: float, tag: str = "", hidden: bool = False
    ) -> None:
        """Add a hole with its center cross and its mark."""
        x, y = self.paper(center)
        radius = diameter / 2 / self.sheet.scale
        reach = radius + 1.2
        width, dash = ("thin", "hidden") if hidden else ("outline", "solid")
        self.sheet.circle((x, y), radius, width, dash)
        self.sheet.line((x - reach, y), (x + reach, y), "dimension")
        self.sheet.line((x, y - reach), (x, y + reach), "dimension")
        if tag:
            self.sheet.text((x + reach + 0.5, y), tag, 5, va="center")

    def dimension(
        self,
        start: Point,
        end: Point,
        direction: str,
        offset: float,
        text: str | None = None,
        size: float = 6.5,
    ) -> None:
        """Add a linear dimension between two model points.

        Args:
            start: First point.
            end: Second point.
            direction: ``h`` measures along X, ``v`` along Y.
            offset: Paper distance from the outermost point: positive goes up
                or right, negative down or left.
            text: Replaces the measured value.
            size: Text size in points.
        """
        axis = {"h": 0, "v": 1}[direction]
        a, b = self.paper(start), self.paper(end)
        edge = (max if offset > 0 else min)(a[1 - axis], b[1 - axis])
        at = edge + offset
        sheet = self.sheet

        def point(along: float, across: float) -> Point:
            return (along, across) if axis == 0 else (across, along)

        for p in (a, b):
            side = math.copysign(1, at - p[1 - axis])
            reach = (p[1 - axis] + side * 0.8, at + side * 1.5)
            sheet.line(point(p[axis], reach[0]), point(p[axis], reach[1]), "dimension")
        low, high = sorted((a[axis], b[axis]))
        inside = high - low >= MIN_INSIDE
        beyond = 0.0 if inside else 5.0
        sheet.line(point(low - beyond, at), point(high + beyond, at), "dimension")
        inward = 1 if inside else -1
        sheet.arrow(point(low, at), point(inward, 0))
        sheet.arrow(point(high, at), point(-inward, 0))
        label = text or sheet.number(abs(start[axis] - end[axis]))
        middle = (low + high) / 2 if inside else high + 6
        ha = "center" if inside else "left"
        place = point(middle, at + 0.7 if axis == 0 else at - 0.7)
        sheet.text(place, label, size, ha, "bottom", rotation=90 * axis)

    def ordinates(
        self,
        direction: str,
        datum: float,
        features: Iterable[Point],
        at: float,
        side: int = 1,
        size: float = 5.0,
        zero_at: float = 0.0,
    ) -> list[float]:
        """Add coordinates from one edge, the way they are marked on the part.

        Use a single zero per direction: two origins on the same drawing get
        mixed up in the workshop.

        Args:
            direction: ``h`` for X coordinates, ``v`` for Y.
            datum: Model coordinate of the zero.
            features: Model points to locate.
            at: Paper position of the column or row of figures.
            side: 1 if the figures are right or above, -1 otherwise.
            size: Text size in points.
            zero_at: The other model coordinate of the zero, where its line
                starts.

        Returns:
            Paper positions of the figures, for `Sheet.balloon_column`.
        """
        axis = {"h": 0, "v": 1}[direction]
        sheet = self.sheet
        zero = (datum, zero_at) if axis == 0 else (zero_at, datum)
        # One figure per coordinate, from the feature closest to the figures
        nearest: dict[float, Point] = {}
        for mark in sorted(
            [*features, zero], key=lambda p: side * self.paper(p)[1 - axis]
        ):
            nearest[round(mark[axis], 6)] = mark
        marks = sorted(nearest.values(), key=lambda p: self.paper(p)[axis])
        places = spread(
            [self.paper(p)[axis] for p in marks], size / POINTS_PER_MM * 1.45
        )

        def point(along: float, across: float) -> Point:
            return (along, across) if axis == 0 else (across, along)

        knee = at - side * 3.5
        for mark, place in zip(marks, places, strict=True):
            p = self.paper(mark)
            start = point(p[axis], p[1 - axis] + side * 0.8)
            sheet.line(start, point(p[axis], knee), "dimension")
            sheet.line(point(p[axis], knee), point(place, at), "dimension")
            value = abs(mark[axis] - datum)
            sheet.text(
                point(place, at + side * 0.8),
                sheet.number(value),
                size,
                "left" if side > 0 else "right",
                "center",
                rotation=0 if axis else 90,
                bold=value == 0,
            )
        return places
