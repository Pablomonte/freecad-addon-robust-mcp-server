"""Drilling templates: printed at 1:1, laid on the part, punched through."""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from freecad_mcp.fabrication._figure import draw, load_matplotlib, page
from freecad_mcp.fabrication.dxf import Point

A4 = (210.0, 297.0)
MARGIN = 10.0  # mm that printers do not reach
OVERLAP = 10.0  # mm repeated between neighbour pages, to glue them
CHECK_BAR = 100.0
CHECK_SQUARE = 50.0
_DASH = (4.0, 2.0)
TEXTS = {
    "en": {"check": "Check: 100 mm", "print": "Print at 100 %, do not fit to page",
           "sheet": "Sheet {name} of {cols}×{rows} — {title}"},  # noqa: RUF001
    "es": {"check": "Verificar: 100 mm", "print": "Imprimir al 100 %, sin ajustar a la página",
           "sheet": "Hoja {name} de {cols}×{rows} — {title}"},  # noqa: RUF001
}  # fmt: skip


@dataclass
class DrillTemplate:
    """A 1:1 drawing with the holes to mark on a part.

    The origin is the corner that rests on the edges of the part. Put there a
    corner that can be found on the real thing (an inner corner of the
    cabinet, the edge of a profile), not a theoretical axis.

    Attributes:
        title: What it is for.
        width: Width in mm.
        height: Height in mm.
        notes: Lines under the title: where it rests, which face, how many.
        language: ``en`` or ``es``.
    """

    title: str
    width: float
    height: float
    notes: Sequence[str] = ()
    language: str = "en"
    items: list[dict[str, Any]] = field(default_factory=list)

    def line(
        self, start: Point, end: Point, width: float = 0.3, dashed: bool = False
    ) -> None:
        """Add a line."""
        dash = _DASH if dashed else None
        self.items.append(
            {"kind": "line", "points": (start, end), "width": width, "dash": dash}
        )

    def rectangle(self, corner: Point, size: Point, dashed: bool = False) -> None:
        """Add the outline of something that goes there."""
        (x, y), (w, h) = corner, size
        points = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        for start, end in zip(points, [*points[1:], points[0]], strict=True):
            self.line(start, end, dashed=dashed)

    def circle(self, center: Point, diameter: float, width: float = 0.4) -> None:
        """Add a circle."""
        item = {"kind": "circle", "center": center, "radius": diameter / 2}
        self.items.append({**item, "width": width, "dash": None})

    def text(
        self,
        at: Point,
        content: str,
        size: float = 7,
        ha: str = "left",
        bold: bool = False,
    ) -> None:
        """Add a text, size in points."""
        item = {"kind": "text", "at": at, "text": content, "size": size, "ha": ha}
        self.items.append({**item, "va": "center", "rotation": 0, "bold": bold})

    def hole(self, center: Point, diameter: float, label: str = "") -> None:
        """Add a hole: its circle and a cross for the punch."""
        x, y = center
        reach = max(diameter / 2 + 3, 5)
        self.circle(center, diameter)
        self.line((x - reach, y), (x + reach, y), 0.15)
        self.line((x, y - reach), (x, y + reach), 0.15)
        if label:
            self.text((x + reach + 1.5, y), label, 6)

    def scale_check(self, at: Point) -> None:
        """Add a 100 mm bar and a 50 mm square to measure the print.

        Both are needed: a printer may scale width and height differently.
        """
        x, y = at
        self.line((x, y), (x + CHECK_BAR, y), 0.5)
        for i in range(11):
            self.line((x + 10 * i, y), (x + 10 * i, y + (1.5 if i % 5 else 3)))
        self.text(
            (x + CHECK_BAR / 2, y + 6), TEXTS[self.language]["check"], 6, "center"
        )
        self.rectangle((x + CHECK_BAR + 10, y), (CHECK_SQUARE, CHECK_SQUARE))
        center = (x + CHECK_BAR + 10 + CHECK_SQUARE / 2, y + CHECK_SQUARE / 2)
        self.text(center, "50 × 50 mm", 6, "center")  # noqa: RUF001

    def title_block(self, at: Point) -> None:
        """Write the title, the notes and how to print."""
        x, y = at
        self.text((x, y), self.title, 10, bold=True)
        for i, note in enumerate([*self.notes, TEXTS[self.language]["print"]]):
            self.text((x, y - 6 - 4.5 * i), note, 6)

    def _page(self, size: Point, corner: Point) -> Any:
        figure, axes = page(*size, *corner)
        for item in self.items:
            draw(axes, item)
        return figure, axes

    def save_pdf(self, path: str | Path) -> None:
        """Write a single page at 1:1, for a plotter."""
        figure, _ = self._page(
            (self.width + 2 * MARGIN, self.height + 2 * MARGIN), (-MARGIN, -MARGIN)
        )
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # Without date, the same template always gives the same file
        figure.savefig(path, metadata={"CreationDate": None})
        load_matplotlib().close(figure)

    def tiles(self, paper: Point = A4) -> tuple[Point, list[tuple[str, Point]]]:
        """Return the paper, turned if that saves pages, and where each page goes.

        Args:
            paper: Paper size in mm.

        Returns:
            The paper size and a (name, lower left corner) pair per page: A1 is
            the top left one, letters go right and numbers down.
        """

        def grid(size: Point) -> tuple[int, int]:
            usable = (size[0] - 2 * MARGIN, size[1] - 2 * MARGIN)
            return tuple(
                1 if d <= u else math.ceil((d - OVERLAP) / (u - OVERLAP))
                for d, u in zip((self.width, self.height), usable, strict=True)
            )  # type: ignore[return-value]

        turned = (paper[1], paper[0])
        paper = min((paper, turned), key=lambda p: math.prod(grid(p)))
        cols, rows = grid(paper)
        w, h = paper[0] - 2 * MARGIN, paper[1] - 2 * MARGIN
        pages = []
        for row in range(rows):
            for col in range(cols):
                x = col * (w - OVERLAP) if cols > 1 else (self.width - w) / 2
                top = self.height - h - row * (h - OVERLAP)
                y = top if rows > 1 else (self.height - h) / 2
                pages.append((f"{chr(ord('A') + col)}{row + 1}", (x, y)))
        return paper, pages

    def save_tiled_pdf(self, path: str | Path, paper: Point = A4) -> int:
        """Write the drawing on several pages to glue together.

        Args:
            path: File to write.
            paper: Paper size in mm.

        Returns:
            Number of pages.
        """
        from matplotlib.backends.backend_pdf import PdfPages

        plt = load_matplotlib()
        paper, pages = self.tiles(paper)
        w, h = paper[0] - 2 * MARGIN, paper[1] - 2 * MARGIN
        cols = len({x for _, (x, _) in pages})
        rows = len(pages) // cols
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with PdfPages(path, metadata={"CreationDate": None}) as pdf:
            for name, (x, y) in pages:
                figure, axes = self._page(paper, (x - MARGIN, y - MARGIN))
                if len(pages) > 1:
                    head = TEXTS[self.language]["sheet"].format(
                        name=name, cols=cols, rows=rows, title=self.title
                    )
                    axes.text(x, y + h + 3, head, fontsize=7, fontweight="bold")
                    # Trim here the page that goes on top
                    axes.add_patch(
                        plt.Rectangle((x, y), w, h, fill=False, lw=0.2, ls=":")
                    )
                pdf.savefig(figure)
                plt.close(figure)
        return len(pages)

    @classmethod
    def from_spec(cls, spec: dict[str, Any]) -> "DrillTemplate":
        """Build a template from plain data (see the `create_drill_template` tool)."""
        width, height = spec["size"]
        template = cls(
            spec["title"],
            width,
            height,
            spec.get("notes", ()),
            spec.get("language", "en"),
        )
        if template.language not in TEXTS:
            raise ValueError(f"Unknown language: {template.language}")
        template.rectangle((0, 0), (width, height))
        for hole in spec.get("holes", ()):
            template.hole(**hole)
        for outline in spec.get("outlines", ()):
            template.rectangle(outline["corner"], outline["size"], dashed=True)
            if outline.get("label"):
                x, y = outline["corner"]
                template.text((x + 2, y + 4), outline["label"], 6)
        template.title_block(tuple(spec.get("title_at", (8, height - 10))))
        template.scale_check(tuple(spec.get("check_at", (8, 8))))
        return template
