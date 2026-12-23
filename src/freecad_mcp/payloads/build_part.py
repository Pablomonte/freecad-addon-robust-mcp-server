"""Build a part by adding and cutting boxes and cylinders, checking every step."""

import json

import FreeCAD as App

from freecad_mcp.payloads.common import exact_box, find_document

EPSILON = 1e-6
# Fraction of a cylinder inside the part below which the hole looks like a mistake
SHALLOW = 0.6
SIZE_TOLERANCE = 0.01
STEPS_PROPERTY = "BuildPartSteps"
# Turn the Z axis of a cylinder to each direction
TURNS = {
    "x": App.Rotation(App.Vector(0, 1, 0), 90),
    "y": App.Rotation(App.Vector(1, 0, 0), -90),
    "z": App.Rotation(),
}


def rounded(values):
    """Return the numbers with three decimals, without negative zeros."""
    return [round(v, 3) + 0.0 for v in values]


def span(shape):
    """Describe the space a shape takes."""
    box = rounded(exact_box(shape))
    return f"from {box[:3]} to {box[3:]}"


def make_primitive(doc, name, step, position):
    """Create the box or cylinder of a step at one of its positions."""
    if step["shape"] == "box":
        obj = doc.addObject("Part::Box", name)
        obj.Length, obj.Width, obj.Height = step["size"]
        turn = App.Rotation()
    else:
        obj = doc.addObject("Part::Cylinder", name)
        obj.Radius = step["diameter"] / 2
        obj.Height = step["height"]
        turn = TURNS[step["axis"]]
    obj.Placement = App.Placement(App.Vector(*position), turn)
    return obj


def pass_through(step, shape):
    """Return the step with its cylinders going through the whole part."""
    box = exact_box(shape)
    i = "xyz".index(step["axis"])
    return {
        **step,
        "height": box[i + 3] - box[i] + 2,
        "at": [[*p[:i], box[i] - 1, *p[i + 1 :]] for p in step["at"]],
    }


def check_size(part, expected, reach):
    """Raise if the part does not measure what the client asked for."""
    box = exact_box(part.Shape)
    size = [box[i + 3] - box[i] for i in range(3)]
    if all(abs(a - b) <= SIZE_TOLERANCE for a, b in zip(size, expected, strict=True)):
        return
    details = []
    for i, axis in enumerate("XYZ"):
        if abs(size[i] - expected[i]) > SIZE_TOLERANCE:
            first = min(reach, key=lambda item: item[1][i])[0]
            last = max(reach, key=lambda item: item[1][i + 3])[0]
            details.append(
                f"along {axis} it goes from {box[i]:g} (step {first}) to "
                f"{box[i + 3]:g} (step {last})"
            )
    raise ValueError(
        f"The part measures {rounded(size)}, but total_size is {rounded(expected)}: "
        f"{'; '.join(details)}. Correct those steps. Nothing was created."
    )


def check_position(number, step, part, tool):
    """Raise if a solid does nothing, because its position is wrong.

    Returns the fraction of the solid that is inside the part.
    """
    common = part.Shape.common(tool.Shape).Volume
    place = f"Step {number}: the {step['shape']} {span(tool.Shape)}"
    if step["action"] == "cut" and common < EPSILON:
        raise ValueError(
            f"{place} is outside the part, which goes {span(part.Shape)}, so it cuts "
            "nothing. Correct its position or size. Nothing was created."
        )
    if step["action"] == "add" and tool.Shape.Volume - common < EPSILON:
        raise ValueError(
            f"{place} is already inside the part, so it adds nothing. Use the action "
            "cut to make a hollow. Nothing was created."
        )
    return common / tool.Shape.Volume


def combine(doc, name, kind, objects):
    """Create a boolean of the objects and hide them."""
    result = doc.addObject(f"Part::{kind}", name)
    if kind == "Cut":
        result.Base, result.Tool = objects
    else:
        result.Shapes = objects
    if hasattr(result, "Refine"):
        result.Refine = True
    if App.GuiUp:
        for obj in objects:
            obj.ViewObject.Visibility = False
    return result


def build(doc, name, steps, total_size):
    """Create the objects of the part; return the last one and the report."""
    part, report, reach = None, [], []
    for number, step in enumerate(steps, 1):
        if step.get("through"):
            step = pass_through(step, part.Shape)  # noqa: PLW2901
        single = len(steps) == 1 and len(step["at"]) == 1
        tool_name = name if single else f"{name}_{number}_{step['shape']}"
        tools = [
            make_primitive(doc, tool_name, step, position) for position in step["at"]
        ]
        doc.recompute()
        if step["action"] == "add":
            reach += [(number, exact_box(tool.Shape)) for tool in tools]
        before = part.Shape.Volume if part else 0.0
        inside = [check_position(number, step, part, t) for t in tools if part]
        # The last boolean takes the name of the part
        last = name if number == len(steps) else f"{name}_{number}"
        if step["action"] == "cut":
            tool = tools[0]
            if len(tools) > 1:
                tool = combine(doc, f"{name}_{number}_cuts", "MultiFuse", tools)
            part = combine(doc, last, "Cut", [part, tool])
        else:
            solids = [part, *tools] if part else tools
            part = solids[0]
            if len(solids) > 1:
                part = combine(doc, last, "MultiFuse", solids)
        doc.recompute()
        if not part.isValid() or part.Shape.isNull() or not part.Shape.Solids:
            raise ValueError(
                f"Step {number} leaves no solid ({part.getStatusString()}). "
                "Nothing was created."
            )
        report.append(
            {
                "step": number,
                "operation": f"{step['action']} {len(tools)} {step['shape']}",
                "volume_change": round(part.Shape.Volume - before, 3),
            }
        )
        shallow = step["shape"] == "cylinder" and not step.get("through")
        if step["action"] == "cut" and shallow and min(inside) < SHALLOW:
            report[-1]["warning"] = (
                f"Only {min(inside):.0%} of the cylinder is inside the part. `at` is "
                "the start of the cylinder, not its middle. Is the hole too shallow? "
                "Use through=true for a hole through the whole part."
            )
    check_size(part, total_size, reach)
    return part, report


def remove_tree(doc, obj):
    """Remove an object and the operands that nothing else uses."""
    operands = list(obj.OutList)
    doc.removeObject(obj.Name)
    for operand in operands:
        if not operand.InList:
            remove_tree(doc, operand)


def main(params):
    """Build the part in one transaction and return its measures."""
    if params["doc_name"] or App.ActiveDocument:
        doc = find_document(params["doc_name"])
    else:
        doc = App.newDocument(params["name"])
    name, plan = params["name"], (params["steps"], params["total_size"])
    previous = doc.getObject(name)
    if previous is not None and not hasattr(previous, STEPS_PROPERTY):
        raise ValueError(f"{name!r} was not made with build_part: use another name")
    if previous is not None and not params["replace"]:
        raise ValueError(f"{name!r} already exists: use replace=true to draw it again")

    existing = {obj.Name for obj in doc.Objects}
    doc.openTransaction(f"Build {name}")
    try:
        # Build aside, so that a mistake does not lose the previous part
        part, report = build(doc, f"{name}_new" if previous else name, *plan)
        if previous is not None:
            for obj in [o for o in doc.Objects if o.Name not in existing]:
                doc.removeObject(obj.Name)
            remove_tree(doc, previous)
            part, report = build(doc, name, *plan)
        part.addProperty("App::PropertyString", STEPS_PROPERTY, "Part")
        setattr(part, STEPS_PROPERTY, json.dumps(params["steps"]))
        part.setEditorMode(STEPS_PROPERTY, 1)
        doc.recompute()
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        if not doc.UndoMode:  # Headless: there is no transaction to roll back
            for obj in reversed([o for o in doc.Objects if o.Name not in existing]):
                doc.removeObject(obj.Name)
        raise

    if App.GuiUp and previous is None:
        import FreeCADGui

        FreeCADGui.SendMsgToActiveView("ViewFit")
    box = exact_box(part.Shape)
    solids = len(part.Shape.Solids)
    result = {
        "name": part.Name,
        "document": doc.Name,
        "steps": report,
        "volume": round(part.Shape.Volume, 3),
        "size": rounded(box[i + 3] - box[i] for i in range(3)),
        "bounding_box": {"min": rounded(box[:3]), "max": rounded(box[3:])},
        "solids": solids,
    }
    if solids > 1:
        result["warning"] = f"The part is in {solids} loose pieces that do not touch"
    return result
