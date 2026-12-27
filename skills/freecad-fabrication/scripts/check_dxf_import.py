"""Import every DXF of a folder in FreeCAD. For `freecad-bridge job`.

Variables: FOLDER. Uses the same importer as *File > Open*.
"""

import time
from pathlib import Path

import FreeCAD
import importDXF

prefs = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
shown = prefs.GetBool("dxfShowDialog", True)
prefs.SetBool("dxfShowDialog", False)  # a dialog would block the bridge
folder = Path(globals()["FOLDER"])  # defined by the caller
_result_ = []
empty = []
try:
    for path in sorted(folder.rglob("*.dxf")):
        before, start = set(FreeCAD.listDocuments()), time.time()
        importDXF.open(str(path))
        new = set(FreeCAD.listDocuments()) - before
        objects = sum(len(FreeCAD.getDocument(n).Objects) for n in new)
        for name in new:
            FreeCAD.closeDocument(name)
        seconds = round(time.time() - start, 2)
        _result_.append({"file": path.name, "objects": objects, "seconds": seconds})
        if not objects:
            empty.append(path.name)
finally:
    prefs.SetBool("dxfShowDialog", shown)
if empty:
    raise AssertionError("Nothing imported from: " + ", ".join(empty))
