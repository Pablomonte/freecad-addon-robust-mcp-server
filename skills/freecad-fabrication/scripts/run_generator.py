"""Run a model generator with its latest code. For `freecad-bridge job`.

Variables: FOLDER (folder of the generator), MODULE (its name), FUNCTION (what
to call, `build` if missing), RELOAD (other modules of the folder to reload
first, separated by commas).
"""

import importlib
import sys

import FreeCAD

for name in list(FreeCAD.listDocuments()):  # openDocument would return these
    FreeCAD.closeDocument(name)
options = globals()  # the caller defines the variables
if options["FOLDER"] not in sys.path:
    sys.path.insert(0, options["FOLDER"])
for name in [*options.get("RELOAD", "").split(","), options["MODULE"]]:
    if name:
        module = importlib.reload(importlib.import_module(name))
getattr(module, options.get("FUNCTION", "build"))()
_result_ = {
    doc.Name: {"file": doc.FileName, "objects": len(doc.Objects)}
    for doc in FreeCAD.listDocuments().values()
}
