---
name: freecad-fabrication
description: Take a FreeCAD assembly to the workshop and to its manual. Use when generating or regenerating a model with Python scripts, checking interferences or clearance along a movement, exporting a STEP that keeps positions and colors, making drawings, cutting DXF, drilling templates or flat patterns, rendering figures, or building an assembly manual from CAD. Also when FreeCAD hangs, times out or closes while driven through the MCP bridge.
---

# FreeCAD fabrication

How to keep one source of truth and derive everything else from it: model, checks, drawings, cutting files, figures and manual.

## Tools

Through the Robust MCP Server, or from a shell with `freecad-bridge` (`launch`, `exec`, `job`, `wait`, `jobs`, `stop`).

| Need                                             | Tool                                                          |
| ------------------------------------------------ | ------------------------------------------------------------- |
| Run something that takes more than a few seconds | `start_python_job` or `background=True`, then `wait_for_job`  |
| STEP for a supplier or a manual                  | `export_verified_step`                                        |
| Do pieces overlap?                               | `check_interferences`                                         |
| Does it hit something while it moves?            | `check_motion_clearance`                                      |
| Do the quantities match the bill of materials?   | `get_parts_list`                                              |
| Does it hold the load? Does it vibrate?          | `list_faces`, `run_static_analysis`, `run_modal_analysis`     |
| Figures for a document                           | `render_views`                                                |
| A 3D view in a web page                          | `export_html_viewer`                                          |
| Cut, drill, fold                                 | `create_cut_dxf`, `export_face_dxf`, `calculate_flat_pattern` |
| Check any DXF before sending it                  | `inspect_dxf`, `preview_dxf`                                  |
| Mark holes on the real part                      | `create_drill_template`                                       |
| Drawing sheets with title block                  | Python: `freecad_mcp.fabrication.sheet`                       |

`start_python_job` needs `FREECAD_ENABLE_UNSAFE_TOOLS=true`. The rest do not.

## Working order

1. **Parameters in one file.** The generator script holds every dimension as a named constant. Drawings, templates and bill of materials import them; nobody retypes a number. Only constants are needed there, so those scripts run without FreeCAD by replacing `FreeCAD` and `Part` with `unittest.mock.MagicMock()` before importing the generator.
2. **Regenerate** with a job (`scripts/run_generator.py`). It closes open documents and reloads modules: both keep old versions otherwise.
3. **Check before deriving anything:** `check_interferences`, then `check_motion_clearance` for whatever moves. Overlaps inside one group are usually simplifications of the model; list the known ones in `accepted_pairs` with the reason.
4. **Freeze the source.** Copy the FCStd to the manual and record its SHA-256. Every figure and STEP is made from that copy.
5. **Derive:** STEP, figures, viewer, DXF, drawings, templates. Compare with the previous version (`cmp`, SHA-256) and replace only what changed.
6. **Look at the result.** Open each figure and drawing; counts and checksums do not show a label over a dimension.

## Rules

- Mark each figure in working notes as verified, given by the user, assumed or estimated. An assumed dimension that reaches a drawing is listed for decision, not hidden.
- Measure the real part before dimensioning around it: catalogue and bought part differ.
- The manual and the drawings describe the current design only: no "before/now", no status legends, no "pending" boxes. Open decisions go to a separate list.
- Never save the user's document while exporting or rendering, and never close a FreeCAD you did not open.

## References

- `references/pitfalls.md`: what hangs, closes or lies, and why. Read it when something fails and before writing a script for the bridge.
- `references/drawing-conventions.md`: sheets, dimensions, balloons, DXF layers, templates.
- `references/manual-pipeline.md`: from the frozen FCStd to the site and the PDF.

## Scripts

Run with `freecad-bridge job <script> NAME=value` or `start_python_job(script_path=..., variables=...)`:

- `scripts/run_generator.py FOLDER= MODULE= [FUNCTION=build]`: reload a generator and run it.
- `scripts/run_unittests.py FOLDER= MODULE=`: unit tests that need FreeCAD.
- `scripts/check_dxf_import.py FOLDER=`: import every DXF of a folder and count what arrives.
