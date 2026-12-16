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
_result_ = []
try:
    for path in sorted(Path(FOLDER).rglob("*.dxf")):  # noqa: F821
        before, start = set(FreeCAD.listDocuments()), time.time()
        importDXF.open(str(path))
        new = set(FreeCAD.listDocuments()) - before
        objects = sum(len(FreeCAD.getDocument(n).Objects) for n in new)
        for name in new:
            FreeCAD.closeDocument(name)
        seconds = round(time.time() - start, 2)
        _result_.append({"file": path.name, "objects": objects, "seconds": seconds})
finally:
    prefs.SetBool("dxfShowDialog", shown)
empty = [r["file"] for r in _result_ if not r["objects"]]
if empty:
    raise AssertionError("Nothing imported from: " + ", ".join(empty))
