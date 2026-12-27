"""Tests for the fabrication library (no FreeCAD needed)."""

import math
import re
from itertools import pairwise
from typing import Any, ClassVar

import ezdxf
import pytest
from ezdxf import recover

from freecad_mcp.fabrication import (
    CutPiece,
    flat_pattern,
    inspect_dxf,
    read_dxf,
    spread,
    spread_avoiding,
    write_cut_dxf,
)
from freecad_mcp.fabrication.dxf import bounding_box, format_number
from freecad_mcp.fabrication.preview import preview_dxf
from freecad_mcp.fabrication.sheet import Sheet, View
from freecad_mcp.fabrication.template import A4, DrillTemplate

HALF_DISC = [
    {"type": "line", "start": [0, 0], "end": [100, 0]},
    {"type": "arc", "center": [100, 25], "radius": 25, "start": -90, "end": 90},
    {"type": "line", "start": [100, 50], "end": [0, 50]},
    {"type": "line", "start": [0, 50], "end": [0, 0]},
]


def pdf_pages(path):
    """Return the (width, height) in mm of each page."""
    boxes = re.findall(rb"/MediaBox \[ ?0 0 ([\d.]+) ([\d.]+) ?\]", path.read_bytes())
    return [(float(w) * 25.4 / 72, float(h) * 25.4 / 72) for w, h in boxes]


class TestLayout:
    def test_spread_keeps_order_and_gap(self):
        wanted = [0, 1, 2, 50, 51]
        placed = spread(wanted, 8)
        assert all(b - a >= 8 - 1e-9 for a, b in pairwise(placed))
        assert placed[:3] == pytest.approx([-7, 1, 9])  # centered on their mean

    def test_spread_leaves_free_values_alone(self):
        assert spread([0, 20, 40], 8) == [0, 20, 40]

    def test_spread_avoiding_stays_clear(self):
        placed = spread_avoiding([10, 12], 8, avoid=[11], clear=4)
        assert all(abs(p - 11) >= 4 - 1e-9 for p in placed)
        assert placed[1] - placed[0] >= 8 - 1e-9


class TestFlatPattern:
    def test_square_bend(self):
        pattern = flat_pattern([20, 50], [90], 1.5, 1.5, 0.4)
        allowance = math.pi / 2 * (1.5 + 0.4 * 1.5)
        assert pattern.length == pytest.approx(20 + 50 - 2 * 3 + allowance)
        assert pattern.bend_lines == pytest.approx((20 - 3 + allowance / 2,))

    def test_symmetric_channel_folds_symmetrically(self):
        pattern = flat_pattern([20, 80, 20], [83, 83], 1.5, 1.5)
        first, second = pattern.bend_lines
        assert first == pytest.approx(pattern.length - second)

    @pytest.mark.parametrize(
        "args",
        [
            ([20, 50], [90, 90], 1, 1),
            ([20, 50], [180], 1, 1),
            ([20, 50], [90], 0, 1),
            ([1, 50], [90], 2, 2),
        ],
    )
    def test_rejects_impossible_profiles(self, args):
        with pytest.raises(ValueError):
            flat_pattern(*args)


class TestCutDxf:
    @pytest.fixture
    def panel(self):
        piece = CutPiece("AB-01 · Ø panel", reference_x="right")
        piece.rectangle(500, 1000)
        piece.hole((40, 100), 8, 13, tag="T1")
        piece.hole((460, 900), 4.5)
        piece.hole((100, 100), 8, 13, back=True)
        piece.edge_hole((0, 500), (1, 0), 3, 25, "S1")
        piece.fold((0, 800), (500, 800))
        piece.mark((250, 300), "B")
        return piece

    def test_layers_name_the_operation(self, panel, tmp_path):
        report = write_cut_dxf(tmp_path / "a.dxf", [panel])
        assert set(report["layers"]) == {
            "CUT", "FOLD", "MARK", "DIMENSIONS", "TEXT",
            "HOLE_D8_P13", "BACK_D8_P13", "THROUGH_D4_5", "EDGE_D3_P25",
        }  # fmt: skip
        assert report["size_mm"] == [500, 1000]  # dimensions do not count
        assert report["units"] == "mm"

    def test_dimensions_start_at_the_reference_edge(self, panel, tmp_path):
        texts = write_cut_dxf(tmp_path / "a.dxf", [panel])["texts"]
        assert {"460", "40", "100", "900"} <= set(texts)  # X from the right
        assert {"500", "1000"} <= set(texts)  # overall
        assert "AB-01 · Ø panel" in texts

    def test_only_what_freecad_imports_and_a_clean_audit(self, panel, tmp_path):
        other = CutPiece("b", language="es", decimals=2)
        other.add_contour(HALF_DISC)
        other.hole((48.75, 25), 4.5)
        path = tmp_path / "a.dxf"
        report = write_cut_dxf(path, [panel, other])
        assert set(report["entities"]) <= {"LINE", "CIRCLE", "ARC", "TEXT"}
        assert "48,75" in report["texts"]
        doc, auditor = recover.readfile(path)
        assert not auditor.errors
        assert doc.units == ezdxf.units.MM
        assert len(doc.modelspace()) == sum(report["entities"].values())

    def test_pieces_do_not_overlap(self, panel, tmp_path):
        second = CutPiece("b")
        second.rectangle(10, 10, (-300, 0))
        write_cut_dxf(tmp_path / "a.dxf", [panel, second], dimensions=False, gap=60)
        cuts = [e for e in read_dxf(tmp_path / "a.dxf")[0] if e.layer == "CUT"]
        box = bounding_box(cuts[4:])
        assert box is not None
        assert box[0] == pytest.approx(560)

    def test_open_contour_is_rejected(self):
        with pytest.raises(ValueError, match="open at"):
            CutPiece("a").add_contour(HALF_DISC[:-1])

    def test_from_spec(self):
        piece = CutPiece.from_spec(
            {
                "label": "x",
                "outline": [[0, 0], [10, 0], [10, 5]],
                "openings": [[[1, 1], [2, 1], [2, 2]]],
                "holes": [{"center": [8, 2], "diameter": 1}],
                "folds": [{"start": [5, 0], "end": [5, 2]}],
                "marks": [{"center": [5, 1]}],
                "edge_holes": [
                    {"at": [3, 0], "inward": [0, 1], "diameter": 1, "depth": 2}
                ],
                "reference_y": "top",
            },
            language="es",
        )
        assert piece.reference_y == "top"
        assert {"CORTE", "PASANTE_D1", "PLEGADO", "MARCA", "CANTO_D1_P2"} == {
            e.layer for e in piece.entities
        }

    @pytest.mark.parametrize(
        "spec", [{"label": "empty"}, {"size": [1, 1], "language": "xx"}]
    )
    def test_from_spec_rejects(self, spec):
        with pytest.raises(ValueError):
            CutPiece.from_spec(spec)

    def test_arc_extent_includes_quadrants(self, tmp_path):
        piece = CutPiece("a")
        piece.arc((0, 0), 10, 350, 100)  # crosses 0 and 90 degrees
        x0, y0, x1, y1 = piece.box()
        assert (x1, y1) == pytest.approx((10, 10))
        assert (x0, y0) == pytest.approx(
            (10 * math.cos(math.radians(100)), 10 * math.sin(math.radians(350)))
        )

    def test_format_number(self):
        assert format_number(48.75, 2, ",") == "48,75"
        assert format_number(500.0) == "500"
        assert format_number(-0.01) == "0"


class TestInspectDxf:
    def test_warns_about_what_readers_miss(self, tmp_path):
        path = tmp_path / "a.dxf"
        doc = ezdxf.new("R2000", units=ezdxf.units.IN)
        model = doc.modelspace()
        model.add_solid([(0, 0), (1, 0), (0, 1)])
        model.add_line((0, 0), (0, 0))
        doc.saveas(path)
        warnings = " ".join(inspect_dxf(path)["warnings"])
        assert "SOLID" in warnings
        assert "Units are in" in warnings
        assert "no length" in warnings

    def test_bare_entities_file(self, tmp_path):
        path = tmp_path / "a.dxf"
        rows = ["0", "SECTION", "2", "ENTITIES", "0", "CIRCLE", "8", "0"]
        rows += ["10", "5", "20", "5", "40", "2", "0", "ENDSEC", "0", "EOF"]
        path.write_text("\n".join(rows))
        report = inspect_dxf(path)
        assert report["holes"] == [{"layer": "0", "diameter": 4, "count": 1}]
        assert any("header" in w for w in report["warnings"])

    def test_not_a_dxf(self, tmp_path):
        path = tmp_path / "a.dxf"
        path.write_text("hello\nworld\n")
        with pytest.raises(ValueError, match="not an ASCII DXF"):
            inspect_dxf(path)
        path.write_bytes(b"AutoCAD Binary DXF\r\n")
        with pytest.raises(ValueError, match="Binary"):
            inspect_dxf(path)

    def test_preview(self, tmp_path):
        piece = CutPiece("a")
        piece.add_contour(HALF_DISC)
        piece.hole((20, 20), 5)
        write_cut_dxf(tmp_path / "a.dxf", [piece])
        width, height = preview_dxf(tmp_path / "a.dxf", tmp_path / "a.png")
        assert width > height
        assert (tmp_path / "a.png").read_bytes().startswith(b"\x89PNG")


class TestDrillTemplate:
    SPEC: ClassVar[dict[str, Any]] = {
        "title": "Side",
        "size": [460, 540],
        "holes": [{"center": [40, 500], "diameter": 4, "label": "K"}],
        "outlines": [{"corner": [100, 100], "size": [50, 20], "label": "Reed"}],
        "notes": ["Against roof and back"],
    }

    def test_full_page_is_one_to_one(self, tmp_path):
        DrillTemplate.from_spec(self.SPEC).save_pdf(tmp_path / "t.pdf")
        assert pdf_pages(tmp_path / "t.pdf") == [pytest.approx((480, 560), abs=0.01)]

    def test_tiles_cover_the_drawing_with_overlap(self, tmp_path):
        template = DrillTemplate.from_spec(self.SPEC)
        paper, pages = template.tiles()
        xs = sorted({x for _, (x, _) in pages})
        assert xs[0] == 0
        assert xs[1] - xs[0] == pytest.approx(paper[0] - 20 - 10)
        assert xs[-1] + paper[0] - 20 >= 460
        assert min(y for _, (_, y) in pages) <= 0
        assert template.save_tiled_pdf(tmp_path / "t.pdf") == len(pages)
        assert pdf_pages(tmp_path / "t.pdf") == [pytest.approx(paper, abs=0.01)] * len(
            pages
        )

    def test_small_template_takes_one_page(self):
        paper, pages = DrillTemplate("t", 250, 150).tiles(A4)
        assert (paper, len(pages)) == ((297, 210), 1)  # turned

    def test_same_input_same_file(self, tmp_path):
        for name in "ab":
            DrillTemplate.from_spec(self.SPEC).save_pdf(tmp_path / f"{name}.pdf")
        assert (tmp_path / "a.pdf").read_bytes() == (tmp_path / "b.pdf").read_bytes()

    def test_unknown_language(self):
        with pytest.raises(ValueError, match="language"):
            DrillTemplate.from_spec({**self.SPEC, "language": "xx"})


class TestSheet:
    @pytest.fixture
    def view(self):
        return View(Sheet("AB-01", "Side", "MDF", "2", scale=5, language="es"), 60, 50)

    @staticmethod
    def texts(view):
        return [i["text"] for i in view.sheet.items if i["kind"] == "text"]

    def test_scale_and_flip(self, view):
        assert view.paper((500, 100)) == (160, 70)
        assert View(view.sheet, 60, 50, flip_x=True).paper((500, 0)) == (-40, 50)

    def test_dimension_measures_the_model(self, view):
        view.dimension((0, 0), (500, 0), "h", -10)
        view.dimension((0, 0), (0, 48.75), "v", 10)
        view.dimension((0, 0), (10, 0), "h", 10, text="M4")
        assert self.texts(view)[-3:] == ["500", "48,8", "M4"]

    def test_ordinates_have_one_zero_and_no_repeats(self, view):
        holes = [(40, 100), (40, 250), (260, 250)]
        places = view.ordinates("h", 0, holes, at=40, side=-1)
        assert self.texts(view)[-3:] == ["0", "40", "260"]
        assert places == sorted(places)

    def test_balloon_column_is_aligned_and_ordered(self, view):
        parts = [(1, (80, 100)), (2, (90, 101)), (3, (70, 150))]
        view.sheet.balloon_column(200, parts, knee=120)
        balloons = [
            i["center"]
            for i in view.sheet.items
            if i["kind"] == "circle" and i["radius"] == 3
        ]
        assert {x for x, _ in balloons} == {200}
        assert balloons[1][1] - balloons[0][1] >= 8 - 1e-9
        view.sheet.balloon_row(250, parts)

    def test_table_and_pdf(self, view, tmp_path):
        view.rectangle((0, 0), (500, 900), width="outline")
        view.hole((40, 100), 8, tag="T1")
        view.hole((40, 200), 8, hidden=True)
        view.sheet.arc((100, 100), 5, 0, 90)
        bottom = view.sheet.table(
            (230, 270), [(12, "c"), (50, "l")], ("Pos.", "Part"), [(1, "a"), (2, "b")]
        )
        assert bottom == pytest.approx(270 - 3 * 4.4)
        view.sheet.save(tmp_path / "s.pdf")
        assert pdf_pages(tmp_path / "s.pdf") == [pytest.approx((420, 297), abs=0.01)]
