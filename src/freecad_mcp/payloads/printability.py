"""Check whether a shape can be printed: closed, thick enough, and its size."""

import FreeCAD as App
import Mesh

from freecad_mcp.payloads.common import exact_box, local_shape, world_shape

MAX_SAMPLES = 2000
MAX_TESTS = 100_000_000  # samples x triangles: a few seconds at most


def empty_report(params, reason):
    """Return the report of an object that could not be checked."""
    return {
        "is_valid": False,
        "is_watertight": False,
        "solids": 0,
        "shells": 0,
        "volume": None,
        "bounding_box": None,
        "mesh_stats": None,
        "wall_thickness_estimate": None,
        "thinnest_at": None,
        "min_wall_thickness": params["min_wall_thickness"],
        "warnings": [reason],
    }


def sample_points(facets, wanted):
    """Yield points spread over the surface by area, with the inward direction."""
    areas = [f.Area for f in facets]
    step = sum(areas) / wanted
    for facet, area in zip(facets, areas, strict=True):
        if area <= 0:
            continue
        a, b, c = (App.Vector(*p) for p in facet.Points)
        inward = App.Vector(*facet.Normal) * -1
        # The center of every triangle, and an even grid on the large ones
        n = min(max(1, round((area / step) ** 0.5)), 40)
        for i in range(n):
            for j in range(n - i):
                u, v = (i + 1 / 3) / n, (j + 1 / 3) / n
                yield a + (b - a) * u + (c - a) * v, inward


def thinnest_wall(mesh):
    """Return the smallest thickness found and where, or (None, None).

    Shoots a line into the material from points of the surface and measures
    where it comes out. A wall between two samples may be missed.
    """
    facets = mesh.Facets
    wanted = max(50, min(MAX_SAMPLES, MAX_TESTS // max(len(facets), 1)))
    samples = list(sample_points(facets, wanted))
    stride = max(1, len(samples) // (2 * wanted))
    best, where = None, None
    for point, inward in samples[::stride]:
        hits = mesh.foraminate(tuple(point), tuple(inward))
        depths = [(App.Vector(*h) - point).dot(inward) for h in hits.values()]
        inside = [d for d in depths if d > 1e-3]
        if inside and (best is None or min(inside) < best):
            best, where = min(inside), point
    if best is None:
        return None, None
    return best, [round(c, 3) for c in where]


def mesh_report(mesh):
    """Return the statistics of the mesh."""
    return {
        "triangles": mesh.CountFacets,
        "edges": mesh.CountEdges,
        "components": mesh.countComponents(),
        "non_manifold": bool(mesh.hasNonManifolds()),
        "self_intersections": bool(mesh.hasSelfIntersections()),
        "is_solid": bool(mesh.isSolid()),
    }


def fit_warning(size, printer):
    """Return why the part does not fit as it is oriented, or None."""
    width, depth, height = printer
    small, large = sorted(size[:2])
    if small <= min(width, depth) and large <= max(width, depth) and size[2] <= height:
        return None
    text = "The part measures {:.1f} x {:.1f} x {:.1f} mm".format(*size)
    text += f" and does not fit in {width:g} x {depth:g} x {height:g} mm"
    if all(s <= p for s, p in zip(sorted(size), sorted(printer), strict=True)):
        text += " as it is oriented, but it does lying on another side"
    return text


def main(params):
    """Return the printability report of an object."""
    name = params["object_name"]
    wanted = params["doc_name"]
    doc = App.getDocument(wanted) if wanted else App.ActiveDocument
    if doc is None:
        return empty_report(params, "No active document found")
    obj = doc.getObject(name)
    if obj is None:
        return empty_report(
            params, f"Object '{name}' not found in document '{doc.Name}'"
        )
    if local_shape(obj) is None:
        return empty_report(params, f"Object '{name}' has no shape")

    shape = world_shape(obj)
    valid = bool(shape.isValid())
    watertight = valid and bool(shape.isClosed()) and len(shape.Shells) <= 1
    x0, y0, z0, x1, y1, z1 = exact_box(shape)
    size = (x1 - x0, y1 - y0, z1 - z0)
    warnings = []

    stats, wall, where = None, None, None
    try:
        mesh = Mesh.Mesh(shape.tessellate(params["tessellation_deviation"]))
        stats = mesh_report(mesh)
        if not stats["is_solid"]:
            watertight = False
            warnings.append("Mesh is not solid (has holes or open boundaries)")
        else:
            wall, where = thinnest_wall(mesh)
        if stats["self_intersections"]:
            warnings.append("Mesh has self-intersections")
        if stats["non_manifold"]:
            warnings.append("Mesh has non-manifold geometry")
    except Exception as e:
        warnings.append(f"Mesh analysis unavailable: {e}")

    limit = params["min_wall_thickness"]
    if wall is None:
        warnings.append("Wall thickness could not be measured")
    elif wall < limit - 1e-3:
        warnings.append(
            f"Wall thickness estimate ({wall:.4g} mm) is below threshold of "
            f"{limit} mm near {where}"
        )
    report = {
        "is_valid": valid and watertight,
        "is_watertight": watertight,
        "solids": len(shape.Solids),
        "shells": len(shape.Shells),
        "volume": shape.Volume,
        "bounding_box": {
            "x_min": x0,
            "y_min": y0,
            "z_min": z0,
            "x_max": x1,
            "y_max": y1,
            "z_max": z1,
            "x_length": size[0],
            "y_length": size[1],
            "z_length": size[2],
            "diagonal": sum(s * s for s in size) ** 0.5,
        },
        "mesh_stats": stats,
        "wall_thickness_estimate": wall,
        "thinnest_at": where,
        "min_wall_thickness": limit,
        "warnings": warnings,
    }
    if params["printer_volume"]:
        problem = fit_warning(size, params["printer_volume"])
        report["fits_printer"] = problem is None
        if problem:
            warnings.append(problem)
    if params["density_kg_m3"]:
        report["solid_mass_g"] = shape.Volume * params["density_kg_m3"] * 1e-6
    return report
