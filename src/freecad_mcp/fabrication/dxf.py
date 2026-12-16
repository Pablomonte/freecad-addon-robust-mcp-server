"""Cutting DXF files: one layer per operation, 1:1, with dimensions.

The files follow what CNC, laser and folding shops, and FreeCAD itself, read
without surprises:

- R12 ASCII with complete header and tables. FreeCAD drops the texts of a DXF
  that only has the ENTITIES section.
- Only LINE, CIRCLE, ARC and TEXT. FreeCAD skips SOLID (arrowheads, fills) and
  reports it as an unsupported feature.
- The operation is in the layer name, so the CAM program assigns tools by
  layer: ``THROUGH_D4_5`` is a Ø4.5 through hole, ``HOLE_D8_P13`` a Ø8 hole
  13 mm deep. The decimal point becomes an underscore.
- Only the piece: no title block or notes to delete before cutting.
"""

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from freecad_mcp.fabrication.layout import spread

Point = tuple[float, float]

LAYER_NAMES = {
    "en": {
        "cut": "CUT",
        "fold": "FOLD",
        "mark": "MARK",
        "dimension": "DIMENSIONS",
        "text": "TEXT",
        "through": "THROUGH",
        "hole": "HOLE",
        "back": "BACK",
        "edge": "EDGE",
    },
    "es": {
        "cut": "CORTE",
        "fold": "PLEGADO",
        "mark": "MARCA",
        "dimension": "COTAS",
        "text": "TEXTO",
        "through": "PASANTE",
        "hole": "AGUJERO",
        "back": "INFERIOR",
        "edge": "CANTO",
    },
}
DECIMAL_MARK = {"en": ".", "es": ","}
# AutoCAD color index by kind of layer
COLORS = {
    "cut": 7,
    "fold": 5,
    "mark": 6,
    "dimension": 3,
    "text": 8,
    "through": 1,
    "hole": 4,
    "back": 30,
    "edge": 2,
}
SUPPORTED_BY_FREECAD = frozenset(
    {
        "LINE",
        "CIRCLE",
        "ARC",
        "TEXT",
        "MTEXT",
        "POINT",
        "POLYLINE",
        "VERTEX",
        "SEQEND",
        "LWPOLYLINE",
        "SPLINE",
        "ELLIPSE",
        "INSERT",
        "DIMENSION",
    }
)
TEXT_TYPES = frozenset({"TEXT", "MTEXT", "DIMENSION"})
UNITS = {0: "unitless", 1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}
_CLOSE = 1e-4
_REFERENCE_X = ("left", "right")
_REFERENCE_Y = ("bottom", "top")


def format_number(value: float, decimals: int = 1, mark: str = ".") -> str:
    """Return a dimension without useless zeros, with the given decimal mark."""
    text = f"{value:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return ("0" if text in ("-0", "") else text).replace(".", mark)


@dataclass(frozen=True)
class Entity:
    """One DXF entity, in mm.

    Attributes:
        kind: ``line``, ``circle``, ``arc`` or ``text``.
        layer: Layer name.
        points: Start and end of a line; center or insertion point otherwise.
        radius: Radius of circles and arcs; height of texts.
        angles: Start and end of an arc (counterclockwise), or the rotation of a
            text, in degrees.
        text: Content of a text.
        align: ``left``, ``center`` or ``right``.
    """

    kind: str
    layer: str
    points: tuple[Point, ...]
    radius: float = 0.0
    angles: tuple[float, ...] = ()
    text: str = ""
    align: str = "left"

    def extent(self) -> list[Point]:
        """Return points whose box is the box of the entity (texts excluded)."""
        if self.kind == "line":
            return list(self.points)
        if self.kind == "text":
            return []
        (x, y), r = self.points[0], self.radius
        if self.kind == "circle":
            return [(x - r, y - r), (x + r, y + r)]
        start, end = self.angles
        end += 360 * math.ceil(max(0.0, start - end) / 360)
        quadrants = [q * 90.0 for q in range(-4, 13) if start < q * 90.0 < end]
        return [
            (x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a)))
            for a in (start, end, *quadrants)
        ]


def bounding_box(
    entities: Iterable[Entity],
) -> tuple[float, float, float, float] | None:
    """Return (xmin, ymin, xmax, ymax), or None without geometry."""
    points = [p for e in entities for p in e.extent()]
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class CutPiece:
    """A piece to cut: its geometry and what must be dimensioned.

    Holes, marks and folds are dimensioned from one reference corner, the one
    used to place the piece on the machine or under the square.

    Attributes:
        label: Text under the piece: code, name, material, quantity, seen face.
        reference_x: Edge that coordinates are measured from, left or right.
        reference_y: Edge that coordinates are measured from, bottom or top.
        language: Layer names and decimal mark (``en`` or ``es``).
        decimals: Decimals of the dimensions.
    """

    label: str
    reference_x: str = "left"
    reference_y: str = "bottom"
    language: str = "en"
    decimals: int = 1
    entities: list[Entity] = field(default_factory=list)
    _xs: set[float] = field(default_factory=set, repr=False)
    _ys: set[float] = field(default_factory=set, repr=False)

    def __post_init__(self) -> None:
        """Check the options."""
        if self.language not in LAYER_NAMES:
            raise ValueError(f"Unknown language: {self.language}")
        if self.reference_x not in _REFERENCE_X or self.reference_y not in _REFERENCE_Y:
            raise ValueError("The reference must be left/right and bottom/top")

    # Geometry ----------------------------------------------------------------

    def layer(self, kind: str, diameter: float = 0, depth: float | None = None) -> str:
        """Return the layer name of an operation."""

        def size(value: float) -> str:
            return format_number(value, 2, "_")

        name = LAYER_NAMES[self.language][kind]
        if diameter:
            name += f"_D{size(diameter)}"
        if depth is not None:
            name += f"_P{size(depth)}"
        return name

    def _locate(self, x: float | None = None, y: float | None = None) -> None:
        """Ask for the coordinates of a feature to be dimensioned."""
        if x is not None:
            self._xs.add(round(x, 3))
        if y is not None:
            self._ys.add(round(y, 3))

    def line(self, start: Point, end: Point, kind: str = "cut") -> None:
        """Add a line."""
        self.entities.append(
            Entity("line", self.layer(kind), (tuple(start), tuple(end)))  # type: ignore[arg-type]
        )

    def polygon(self, points: Sequence[Point], kind: str = "cut") -> None:
        """Add a closed outline."""
        for start, end in zip(points, [*points[1:], points[0]], strict=True):
            self.line(start, end, kind)

    def rectangle(self, width: float, height: float, corner: Point = (0, 0)) -> None:
        """Add a rectangular outline or opening."""
        x, y = corner
        self.polygon([(x, y), (x + width, y), (x + width, y + height), (x, y + height)])

    def arc(self, center: Point, radius: float, start: float, end: float) -> None:
        """Add an arc to cut, counterclockwise, in degrees."""
        self.entities.append(
            Entity("arc", self.layer("cut"), (tuple(center),), radius, (start, end))  # type: ignore[arg-type]
        )

    def text(self, at: Point, content: str, height: float = 3.0) -> None:
        """Add a text."""
        self.entities.append(
            Entity("text", self.layer("text"), (at,), height, (0.0,), content)
        )

    def hole(
        self,
        center: Point,
        diameter: float,
        depth: float | None = None,
        back: bool = False,
        tag: str = "",
    ) -> None:
        """Add a hole: through if it has no depth.

        Args:
            center: Center of the hole.
            diameter: Diameter.
            depth: Depth of a blind hole.
            back: The hole is drilled from the face opposite to the one drawn.
            tag: Mark written next to it, the same as in the drawing.
        """
        kind = "through" if depth is None else ("back" if back else "hole")
        x, y = center
        self.entities.append(
            Entity("circle", self.layer(kind, diameter, depth), ((x, y),), diameter / 2)
        )
        if tag:
            self.text((x + diameter / 2 + 1.5, y + 1.5), tag)
        self._locate(x, y)

    def edge_hole(
        self, at: Point, inward: Point, diameter: float, depth: float, tag: str = ""
    ) -> None:
        """Add a hole drilled into an edge: axis and sides, as long as its depth.

        Args:
            at: Point of the edge.
            inward: Unit vector into the piece, along X or Y.
            diameter: Diameter.
            depth: Depth.
            tag: Mark written next to it.
        """
        layer = self.layer("edge", diameter, depth)
        (x, y), (dx, dy) = at, inward
        for side in (0.0, diameter / 2, -diameter / 2):
            start = (x - dy * side, y + dx * side)
            end = (start[0] + dx * depth, start[1] + dy * depth)
            self.entities.append(Entity("line", layer, (start, end)))
        if tag:
            self.text((x + dx * depth + 1.5, y + dy * depth + 1.5), tag)
        if dx == 0:
            self._locate(x=x)
        else:
            self._locate(y=y)

    def fold(self, start: Point, end: Point) -> None:
        """Add a fold line."""
        self.line(start, end, "fold")
        if abs(start[0] - end[0]) < _CLOSE:
            self._locate(x=start[0])
        elif abs(start[1] - end[1]) < _CLOSE:
            self._locate(y=start[1])

    def mark(self, center: Point, tag: str = "", size: float = 5.0) -> None:
        """Mark with a cross where another part goes."""
        x, y = center
        self.line((x - size, y), (x + size, y), "mark")
        self.line((x, y - size), (x, y + size), "mark")
        if tag:
            self.text((x + size + 1, y + 1), tag)
        self._locate(x, y)

    def box(self) -> tuple[float, float, float, float]:
        """Return the limits of the geometry."""
        box = bounding_box(self.entities)
        if box is None:
            raise ValueError(f"The piece {self.label!r} has no geometry")
        return box

    # Dimensions ----------------------------------------------------------------

    def dimensioned(self) -> list[Entity]:
        """Return the entities plus dimensions and label."""
        return [*self.entities, *_Dimensions(self).draw()]

    @classmethod
    def from_spec(cls, spec: dict[str, Any], **defaults: Any) -> "CutPiece":
        """Build a piece from plain data (see the `create_cut_dxf` tool).

        Args:
            spec: Description of the piece.
            defaults: Options for what the description leaves out.

        Returns:
            The piece.
        """
        options = {
            k: spec[k]
            for k in ("reference_x", "reference_y", "language", "decimals")
            if k in spec
        }
        piece = cls(spec.get("label", ""), **{**defaults, **options})
        if "size" in spec:
            piece.rectangle(*spec["size"])
        if "outline" in spec:
            piece.add_contour(spec["outline"])
        for opening in spec.get("openings", ()):
            piece.add_contour(opening)
        for hole in spec.get("holes", ()):
            piece.hole(**hole)
        for hole in spec.get("edge_holes", ()):
            piece.edge_hole(**hole)
        for fold in spec.get("folds", ()):
            piece.fold(**fold)
        for mark in spec.get("marks", ()):
            piece.mark(**mark)
        piece.box()
        return piece

    def add_contour(self, contour: Sequence[Any]) -> None:
        """Add an outline or opening: points, or line/arc/circle segments."""
        if not contour:
            raise ValueError("Empty contour")
        if not isinstance(contour[0], dict):
            self.polygon([(float(x), float(y)) for x, y in contour])
            return
        check_closed(contour)
        for segment in contour:
            if segment["type"] == "line":
                self.line(segment["start"], segment["end"])
            elif segment["type"] == "arc":
                self.arc(
                    segment["center"],
                    segment["radius"],
                    segment["start"],
                    segment["end"],
                )
            else:
                self.entities.append(
                    Entity(
                        "circle",
                        self.layer("cut"),
                        (tuple(segment["center"]),),
                        segment["radius"],
                    )
                )


def check_closed(contour: Sequence[dict[str, Any]], tolerance: float = 1e-3) -> None:
    """Raise unless every end of the contour meets exactly another one.

    A contour with a gap looks right on screen and fails at the machine.

    Args:
        contour: Line, arc and circle segments.
        tolerance: Largest gap accepted, in mm.

    Raises:
        ValueError: If there is a loose end.
    """
    ends: list[Point] = []
    for segment in contour:
        if segment["type"] == "line":
            ends += [tuple(segment["start"]), tuple(segment["end"])]
        elif segment["type"] == "arc":
            (x, y), r = segment["center"], segment["radius"]
            ends += [
                (x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a)))
                for a in (segment["start"], segment["end"])
            ]
    while ends:
        x, y = ends.pop()
        match = min(
            range(len(ends)),
            key=lambda i: math.hypot(ends[i][0] - x, ends[i][1] - y),
            default=None,
        )
        if match is None or math.dist(ends[match], (x, y)) > tolerance:
            raise ValueError(f"The contour is open at ({x:g}, {y:g})")
        ends.pop(match)


class _Dimensions:
    """Dimensions of a piece, with lines and texts only."""

    def __init__(self, piece: CutPiece) -> None:
        """Take the sizes from the piece."""
        self.piece = piece
        self.x0, self.y0, self.x1, self.y1 = piece.box()
        longest = max(self.x1 - self.x0, self.y1 - self.y0)
        self.h = max(2.5, min(7.0, longest / 110))  # text height
        self.layer = piece.layer("dimension")
        self.out: list[Entity] = []

    def _line(self, start: Point, end: Point) -> None:
        self.out.append(Entity("line", self.layer, (start, end)))

    def _text(self, at: Point, value: float, rotation: float, align: str) -> None:
        mark = DECIMAL_MARK[self.piece.language]
        text = format_number(value, self.piece.decimals, mark)
        self.out.append(
            Entity("text", self.layer, (at,), self.h, (rotation,), text, align)
        )

    def _total(self, vertical: bool, at: float, edge: float) -> None:
        """Overall size: `at` is where the dimension line goes."""
        a, b = (self.y0, self.y1) if vertical else (self.x0, self.x1)
        tick = self.h * 0.6
        beyond = math.copysign(tick * 0.5, at - edge)

        def point(along: float, across: float) -> Point:
            return (across, along) if vertical else (along, across)

        for value in (a, b):
            self._line(point(value, edge), point(value, at + beyond))
        self._line(point(a, at), point(b, at))
        for value, sign in ((a, 1), (b, -1)):
            for side in (0.35, -0.35):
                self._line(
                    point(value, at), point(value + sign * tick, at + side * tick)
                )
        shift = -self.h * 0.4 if vertical else self.h * 0.4
        self._text(
            point((a + b) / 2, at + shift), b - a, 90.0 if vertical else 0.0, "center"
        )

    def _coordinates(
        self, vertical: bool, values: set[float], datum: float, edge: float, side: int
    ) -> None:
        """Coordinates from the reference edge; crowded texts are spread."""
        if not values:
            return
        marks = sorted(values | {datum})
        knee, end = edge + side * 2 * self.h, edge + side * 3.5 * self.h

        def point(along: float, across: float) -> Point:
            return (across, along) if vertical else (along, across)

        for value, place in zip(marks, spread(marks, self.h * 1.4), strict=True):
            self._line(point(value, edge + side * 0.5), point(value, knee))
            self._line(point(value, knee), point(place, end))
            # Center the text on its line: it is drawn from its baseline
            base = place + self.h * (-0.35 if vertical else 0.5)
            self._text(
                point(base, end + side * 0.3 * self.h),
                abs(value - datum),
                0.0 if vertical else 90.0,
                "left" if side > 0 else "right",
            )

    def draw(self) -> list[Entity]:
        """Return dimensions and label."""
        piece, h = self.piece, self.h
        from_left = piece.reference_x == "left"
        from_bottom = piece.reference_y == "bottom"
        # Coordinates of X under the piece if measured from its bottom edge
        self._coordinates(
            False,
            piece._xs,
            self.x0 if from_left else self.x1,
            self.y0 if from_bottom else self.y1,
            -1 if from_bottom else 1,
        )
        self._coordinates(
            True,
            piece._ys,
            self.y0 if from_bottom else self.y1,
            self.x0 if from_left else self.x1,
            -1 if from_left else 1,
        )
        below = 9 * h if from_bottom else 3 * h
        self._total(False, self.y0 - below, self.y0)
        self._total(
            True,
            self.x1 + 3 * h if from_left else self.x0 - 3 * h,
            self.x1 if from_left else self.x0,
        )
        if piece.label:
            at = (self.x0, self.y0 - below - 4 * h)
            layer = piece.layer("text")
            self.out.append(Entity("text", layer, (at,), h * 1.1, (0.0,), piece.label))
        return self.out


# Writing ------------------------------------------------------------------------


def layer_kind(name: str) -> str | None:
    """Return the operation in a layer name, or None if it is not one of ours."""
    for names in LAYER_NAMES.values():
        for kind, base in names.items():
            if name == base or name.startswith(base + "_"):
                return kind
    return None


def layer_color(name: str) -> int:
    """Return the AutoCAD color index of a layer."""
    return COLORS.get(layer_kind(name) or "", 7)


def _entity_rows(entity: Entity, dx: float) -> list[str]:
    """Return the DXF groups of an entity, moved `dx` to the right."""

    def n(value: float) -> str:
        return f"{value:.4f}"

    x, y = entity.points[0]
    rows = ["0", entity.kind.upper(), "8", entity.layer]
    rows += ["10", n(x + dx), "20", n(y), "30", "0.0"]
    if entity.kind == "line":
        x, y = entity.points[1]
        return [*rows, "11", n(x + dx), "21", n(y), "31", "0.0"]
    rows += ["40", n(entity.radius)]
    if entity.kind == "arc":
        rows += ["50", n(entity.angles[0]), "51", n(entity.angles[1])]
    if entity.kind == "text":
        # R12 has no encoding for these two: it uses control codes
        text = entity.text.replace("Ø", "%%c").replace("°", "%%d")
        rows += [
            "1",
            " ".join(text.split()),
            "50",
            n(entity.angles[0]),
            "7",
            "STANDARD",
        ]
        align = ("left", "center", "right").index(entity.align)
        if align:
            rows += ["72", str(align), "11", n(x + dx), "21", n(y), "31", "0.0"]
    return rows


def _header(layers: Sequence[str]) -> list[str]:
    """Return the HEADER and TABLES sections."""
    rows = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009"]
    rows += ["9", "$INSUNITS", "70", "4", "9", "$MEASUREMENT", "70", "1"]
    rows += ["0", "ENDSEC", "0", "SECTION", "2", "TABLES"]
    rows += ["0", "TABLE", "2", "LTYPE", "70", "1", "0", "LTYPE", "2", "CONTINUOUS"]
    rows += ["70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0.0"]
    rows += ["0", "ENDTAB", "0", "TABLE", "2", "LAYER", "70", str(len(layers))]
    for name in layers:
        rows += ["0", "LAYER", "2", name, "70", "0", "62", str(layer_color(name))]
        rows += ["6", "CONTINUOUS"]
    rows += ["0", "ENDTAB", "0", "TABLE", "2", "STYLE", "70", "1", "0", "STYLE"]
    rows += ["2", "STANDARD", "70", "0", "40", "0.0", "41", "1.0", "50", "0.0"]
    rows += ["71", "0", "42", "2.5", "3", "txt", "4", ""]
    return [*rows, "0", "ENDTAB", "0", "ENDSEC"]


def write_cut_dxf(
    path: str | Path,
    pieces: Sequence[CutPiece],
    dimensions: bool = True,
    gap: float = 60.0,
) -> dict[str, Any]:
    """Write the pieces side by side in one R12 file.

    Args:
        path: File to write.
        pieces: Pieces. The first one keeps its own origin.
        dimensions: Whether to add dimensions and labels, on their own layers.
        gap: Space between pieces, in mm.

    Returns:
        The report of `inspect_dxf` on the file written.
    """
    if not pieces:
        raise ValueError("There are no pieces to write")
    body: list[str] = []
    layers: set[str] = set()
    edge = 0.0
    for i, piece in enumerate(pieces):
        entities = piece.dimensioned() if dimensions else piece.entities
        left, _, right, _ = bounding_box(entities) or piece.box()
        dx = edge + gap - left if i else 0.0
        edge = right + dx
        layers.update(e.layer for e in entities)
        for entity in entities:
            body += _entity_rows(entity, dx)
    rows = [*_header(sorted(layers)), "0", "SECTION", "2", "ENTITIES", *body]
    rows += ["0", "ENDSEC", "0", "EOF"]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(rows) + "\n", encoding="cp1252", errors="replace")
    return inspect_dxf(target)


# Reading ------------------------------------------------------------------------


def _pairs(path: Path) -> list[tuple[int, str]]:
    """Return the (group code, value) pairs of an ASCII DXF."""
    raw = path.read_bytes()
    if raw.startswith(b"AutoCAD Binary DXF"):
        raise ValueError("Binary DXF files are not supported")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    lines = text.splitlines()
    try:
        return [
            (int(code), value.strip())
            for code, value in zip(lines[::2], lines[1::2], strict=False)
        ]
    except ValueError as e:
        raise ValueError(f"{path.name} is not an ASCII DXF: {e}") from e


def _to_entity(kind: str, groups: dict[int, str]) -> Entity | None:
    """Return the entity of a simple DXF type, or None."""

    def g(code: int) -> float:
        return float(groups.get(code, 0))

    layer, start = groups.get(8, "0"), (g(10), g(20))
    builders: dict[str, Callable[[], Entity]] = {
        "LINE": lambda: Entity("line", layer, (start, (g(11), g(21)))),
        "CIRCLE": lambda: Entity("circle", layer, (start,), g(40)),
        "ARC": lambda: Entity("arc", layer, (start,), g(40), (g(50), g(51))),
        "TEXT": lambda: Entity(
            "text",
            layer,
            (start,),
            g(40),
            (g(50),),
            re.sub("%%c", "Ø", groups.get(1, ""), flags=re.I).replace("%%d", "°"),
            ("left", "center", "right")[int(g(72)) if g(72) in (0, 1, 2) else 0],
        ),
    }
    return builders[kind]() if kind in builders else None


def read_dxf(
    path: str | Path,
) -> tuple[list[Entity], Counter[str], dict[str, str]]:
    """Read the simple entities of an ASCII DXF.

    Args:
        path: File to read.

    Returns:
        The LINE, CIRCLE, ARC and TEXT entities; how many entities there are of
        every type, including the ones not read; and the header variables.
    """
    section = ""
    variable = ""
    header: dict[str, str] = {}
    counts: Counter[str] = Counter()
    entities: list[Entity] = []
    kind, groups = "", dict[int, str]()

    def close() -> None:
        if section == "ENTITIES" and kind not in ("", "SECTION"):
            counts[kind] += 1
            entity = _to_entity(kind, groups)
            if entity:
                entities.append(entity)

    for code, value in _pairs(Path(path)):
        if code == 0:
            close()
            kind, groups = value, {}
            if value == "ENDSEC":
                section = kind = ""
        elif kind == "SECTION" and code == 2:
            section, kind = value, ""  # code 2 also appears inside the header
        elif section == "HEADER" and code == 9:
            variable = value
        elif section == "HEADER" and variable:
            header.setdefault(variable, value)
        else:
            groups.setdefault(code, value)
    close()
    return entities, counts, header


def inspect_dxf(path: str | Path) -> dict[str, Any]:
    """Report what a DXF has and what a shop or FreeCAD may miss from it.

    Args:
        path: File to read.

    Returns:
        Version, units, size (without the dimension layer), entities by type and
        by layer, hole table, texts and warnings.
    """
    entities, counts, header = read_dxf(path)
    warnings = []
    unsupported = sorted(set(counts) - SUPPORTED_BY_FREECAD)
    if unsupported:
        warnings.append(
            "FreeCAD skips these entities when importing: " + ", ".join(unsupported)
        )
    if TEXT_TYPES & set(counts):
        warnings.append(
            "FreeCAD only shows texts and dimension figures with 'Import texts and "
            "dimensions' enabled in its DXF preferences"
        )
    if not counts:
        warnings.append("The file has no entities")
    if "$ACADVER" not in header:
        warnings.append("Without header: some readers drop the texts")
    units = int(header["$INSUNITS"]) if "$INSUNITS" in header else 0
    if units != 4:
        warnings.append(
            f"Units are {UNITS.get(units, units)}: tell the shop the file is in mm"
        )
    zero = [e for e in entities if e.kind == "line" and math.dist(*e.points) < _CLOSE]
    if zero:
        warnings.append(f"{len(zero)} lines have no length")

    box = bounding_box(
        e for e in entities if layer_kind(e.layer) not in ("dimension", "text")
    )
    holes = Counter(
        (e.layer, round(e.radius * 2, 3)) for e in entities if e.kind == "circle"
    )
    unread = sum(counts.values()) - len(entities)
    if unread:
        warnings.append(f"{unread} entities are not counted in size and layers")
    return {
        "path": str(path),
        "version": header.get("$ACADVER"),
        "units": UNITS.get(units, str(units)),
        "entities": dict(sorted(counts.items())),
        "layers": dict(sorted(Counter(e.layer for e in entities).items())),
        "size_mm": [round(box[2] - box[0], 3), round(box[3] - box[1], 3)]
        if box
        else None,
        "box_mm": [round(v, 3) for v in box] if box else None,
        "holes": [
            {"layer": layer, "diameter": d, "count": n}
            for (layer, d), n in sorted(holes.items())
        ],
        "texts": [e.text for e in entities if e.kind == "text"],
        "warnings": warnings,
    }
