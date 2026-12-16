"""Common volume between every pair of pieces of an assembly."""

import itertools

from freecad_mcp.payloads.common import (
    boxes_overlap,
    component_of,
    exact_box,
    find_document,
    solid_leaves,
    world_shape,
)


def is_accepted(a, b, accepted):
    """Tell whether a pair is listed (by name prefix) as known and accepted."""
    return any(
        (a.startswith(p) and b.startswith(q)) or (a.startswith(q) and b.startswith(p))
        for p, q in accepted
    )


def main(params):
    """Compare all the pairs whose boxes overlap."""
    doc = find_document(params["doc_name"])
    objects = solid_leaves(doc, params["object_names"], params["exclude"])
    pieces = []
    for obj in objects:
        shape = world_shape(obj)
        pieces.append((obj.Name, component_of(obj), shape, exact_box(shape)))

    result = {"interferences": [], "accepted": [], "same_component": [], "errors": []}
    compared = 0
    for (na, ga, sa, ba), (nb, gb, sb, bb) in itertools.combinations(pieces, 2):
        if not boxes_overlap(ba, bb):
            continue
        compared += 1
        try:
            common = sa.common(sb)
            volume = common.Volume
        except Exception as e:
            result["errors"].append({"a": na, "b": nb, "error": str(e)})
            continue
        if volume <= params["tolerance_mm3"]:
            continue  # they only touch
        row = {"a": na, "b": nb, "component_a": ga, "component_b": gb}
        row["volume_mm3"] = round(volume, 4)
        row["box_mm"] = [round(v, 3) for v in exact_box(common)]
        if is_accepted(na, nb, params["accepted_pairs"]):
            result["accepted"].append(row)
        elif ga == gb:
            result["same_component"].append(row)
        else:
            result["interferences"].append(row)
    for rows in (result["interferences"], result["accepted"], result["same_component"]):
        rows.sort(key=lambda r: -r["volume_mm3"])
    return {
        "success": True,
        "clean": not result["interferences"] and not result["errors"],
        "piece_count": len(pieces),
        "pairs_compared": compared,
        **result,
    }
