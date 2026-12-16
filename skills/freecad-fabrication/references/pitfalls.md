# Pitfalls

Each one cost time in a real project (an incubator of about 250 pieces, FreeCAD 1.1.3).

## The bridge

- **A request waits 30 seconds; the code goes on.** After a timeout, FreeCAD is still running it, and repeating the request queues it twice. Use jobs.
- **FreeCAD does not answer inside one long native call** (a STEP export, a boolean). `get_job_status` reports it as busy. It is not hung.
- **`sys.exit()` and `unittest.main()`** end a job as failed. With older bridges they closed FreeCAD. Use `unittest.TextTestRunner`.
- **Closing the main window closes the bridge.** Macros written to run alone often end that way: give them a variable to skip it.
- **Modal dialogs block everything.** A new FreeCAD profile asks for the DXF import options: set `dxfShowDialog` to false in `User parameter:BaseApp/Preferences/Mod/Draft` first.
- **FreeCAD may close by itself.** The client then must notice: `freecad-bridge` does. Run `launch` again and repeat the job.
- **Closing the test FreeCAD.** `freecad-bridge stop` closes only the one it opened. By hand, look for the process whose command includes `startup_bridge.py`. `pgrep -f "text"` finds itself if the text is in the same command line.

## Scripts inside FreeCAD

- **Python keeps the first import.** Use `importlib.reload` on every module that changed, dependencies first.
- **`App.openDocument` returns the document already open**, even if the file on disk is newer. Close it before checking a regenerated file.
- **A new FreeCAD does not have your folder in `sys.path`.** A script that worked may have relied on another one that added it.
- **`view.getCameraNode()` fails with "No SWIG wrapped library loaded"** until `from pivy import coin` runs.
- **Files named like standard modules** (`inspect.py`) in the working folder break matplotlib and others: run auxiliary scripts with `python -I`.

## Geometry

- **`obj.Shape` does not include the groups above it.** Exporting leaves of an `App::Part` displaces them. The volume and size of the whole assembly may not reveal it: compare piece by piece.
- **`Shape.BoundBox` may come from the display mesh**: a Ø8 shaft measures 7.94 in a file saved from the GUI. Use `optimalBoundingBox(False, False)`.
- **B-spline faces integrate differently after a STEP round trip** (0.003 % in a loft) although the geometry is the same. Compare volumes with a relative tolerance and positions with an absolute one.
- **`distToShape` is not a collision test.** It can return 1e-14 for pieces that cross with flush faces, and a positive distance for one inside another. Measure the common volume.
- **An assembly that is clean at rest may rub halfway.** Sweep the whole travel and refine near the smallest gap.
- **Modeled threads**: one torus takes 24,000 triangles. A viewer went from 60 MB to 3.6 MB by drawing them as cylinders (`simplify`).

## Files

- **FreeCAD skips `SOLID` in a DXF** (arrowheads, fills) and lists it as an unsupported feature in the report view. Some users see it as "the file does not open".
- **FreeCAD drops the texts of a DXF without header and tables**, and shows texts only with "Import texts and dimensions" enabled.
- **`Gui.open` does not open DXF files.** To reproduce *File › Open*, call `importDXF.open(path)`.
- **Colors in a STEP** need `ImportGui.export` with the GUI running; `Part.export` writes none. A document generated without GUI has no colors at all.
- **`fitAll` frames hidden objects too**, animated view changes do not finish before `saveImage`, and the window cannot grow beyond the screen. `render_views` deals with the three.
- **Dates inside PDF files** make every regeneration look like a change. Pass a fixed revision date and drop the creation date.
