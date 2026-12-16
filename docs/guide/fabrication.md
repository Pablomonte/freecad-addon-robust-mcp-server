# From the Model to the Workshop

Tools to check an assembly and to derive from it everything needed to build it: STEP files, cutting DXF, drilling templates, drawings, figures and an animated view for the manual.

The same knowledge, written for AI agents, is in `skills/freecad-fabrication/` in the repository. Its `references/pitfalls.md` explains most hangs and wrong exports. To use it in Claude Code, link the folder into `~/.claude/skills/`.

---

## Long Work: Jobs

A request waits 30 seconds. After that the client gives up, but the code goes on in FreeCAD. For longer work, start a job:

```python
job = await check_interferences(background=True)
report = await wait_for_job(job["job_id"], timeout_s=300)
```

Every assembly tool accepts `background=True`. With the unsafe tools enabled, `start_python_job` runs any code or script file the same way.

A job runs on FreeCAD's main thread, in its turn. The interface does not respond meanwhile, and jobs do not overlap.

## Checking an Assembly

```python
# Pieces that occupy the same space. Known overlaps are reported apart.
await check_interferences(accepted_pairs=[["bearing_", "housing_"]], background=True)

# Does the tray hit the deflector when it tilts?
await check_motion_clearance(
    moving=["tray_1"], fixed=["deflector"],
    axis_point=[0, 260, 479], direction=[1, 0, 0],
    start=-25, stop=32, step=1,
)

# Do the quantities match the bill of materials?
await get_parts_list(csv_path="parts.csv")
```

Groups (`App::Part`) are named like pieces and include everything inside them.

## Exporting

`export_verified_step` writes the pieces with their names and colors, reads the file back and compares each solid with the model. Its manifest records the check and the SHA-256 of the source document.

The plain exporters (`export_step`, `export_stl`...) also place pieces in global coordinates, but join them in one shape and verify nothing.

## Cutting Files

```python
await create_cut_dxf("side.dxf", [{
    "label": "AB-01 Side panel - MDF 18 - 2 pcs - inner face",
    "size": [500, 900],
    "reference_x": "right",
    "holes": [
        {"center": [40, 100], "diameter": 8, "depth": 13, "tag": "T1"},
        {"center": [260, 700], "diameter": 28, "tag": "M"},
    ],
    "edge_holes": [
        {"at": [0, 450], "inward": [1, 0], "diameter": 3, "depth": 25, "tag": "S1"},
    ],
}])
```

The layer names the operation, so the CAM program assigns tools by layer:

| Layer (`en`)   | Layer (`es`)      | Content                                   |
| -------------- | ----------------- | ----------------------------------------- |
| `CUT`          | `CORTE`           | Outline and openings                      |
| `FOLD`         | `PLEGADO`         | Fold lines                                |
| `THROUGH_D4_5` | `PASANTE_D4_5`    | Through hole, Ø4.5                        |
| `HOLE_D8_P13`  | `AGUJERO_D8_P13`  | Blind hole in the face drawn, Ø8, 13 deep |
| `BACK_D8_P13`  | `INFERIOR_D8_P13` | The same in the opposite face             |
| `EDGE_D3_P25`  | `CANTO_D3_P25`    | Hole into an edge, as long as its depth   |
| `MARK`         | `MARCA`           | Cross where another part goes             |
| `DIMENSIONS`   | `COTAS`           | Dimensions, from the reference corner     |
| `TEXT`         | `TEXTO`           | Label and marks                           |

`export_face_dxf` takes the geometry from a flat face of the model instead. Check any DXF, yours or not, with `inspect_dxf` and `preview_dxf`.

## Figures and Animated View

`render_views` shows only the pieces asked for, frames them and trims the border. It needs the GUI.

`export_html_viewer` writes one HTML file that opens offline. A slider moves the groups:

```python
await export_html_viewer(
    "tilt.html",
    [
        {"name": "Tray", "objects": ["tray_1"],
         "motion": {"type": "rotate", "point": [0, 260, 479], "axis": [1, 0, 0]}},
        {"name": "Link", "objects": ["link"],
         "motion": {"type": "follow", "pivot": [0, 260, 479], "axis": [1, 0, 0],
                    "point": [0, 160, 481]}},
        {"name": "Cabinet"},
    ],
    title="Tray tilt",
    control={"min": -24, "max": 32, "max_reason": "limit switch"},
    simplify=["lead_screw"],
)
```

In a web page, use an iframe with `tilt.html?embed`. `?at=12` shows a fixed position.

## Drawings and Templates from Python

The drawing library works without FreeCAD or the MCP server. It needs `pip install "freecad-robust-mcp[fabrication]"`.

```python
from freecad_mcp.fabrication.sheet import Sheet, View

sheet = Sheet("AB-01", "Side panel", "MDF 18", "2", scale=5, revision="R00 2026-12-16")
view = View(sheet, 70, 60)
view.rectangle((0, 0), (500, 900), width="outline")
holes = [(40, 100), (40, 250), (260, 700)]
for i, center in enumerate(holes, start=1):
    view.hole(center, 8, tag=f"T{i}")
view.dimension((0, 0), (500, 0), "h", -22)
view.ordinates("v", 0, holes, at=58, side=-1)
sheet.balloon_column(200, [(i, view.paper(c)) for i, c in enumerate(holes, start=1)])
sheet.save("AB-01_side-panel.pdf")
```

`freecad_mcp.fabrication.template.DrillTemplate` makes 1:1 templates, the same as the `create_drill_template` tool.

## From a Terminal: `freecad-bridge`

Runs scripts in a FreeCAD session without an MCP client:

```bash
export FREECAD_BINARY=~/Applications/FreeCAD.AppImage
freecad-bridge launch                                  # open FreeCAD with the bridge
freecad-bridge exec script.py NAME=value               # short code
freecad-bridge job regenerate.py FOLDER=$PWD           # long code, followed to the end
freecad-bridge job regenerate.py FOLDER=$PWD --detach  # prints the job id
freecad-bridge wait <job id>
freecad-bridge jobs
freecad-bridge stop                                    # closes only the FreeCAD it opened
```

Each `NAME=value` arrives as a text variable. The script assigns `_result_` to print data as JSON.

This command runs arbitrary code in FreeCAD, like any script run by hand. It does not depend on `FREECAD_ENABLE_UNSAFE_TOOLS`, which limits what an MCP client can do.
