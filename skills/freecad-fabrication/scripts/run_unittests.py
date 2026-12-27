"""Run unit tests that need FreeCAD. For `freecad-bridge job`.

Variables: FOLDER (folder of the tests), MODULE (test module).
`unittest.main()` is not an option: it calls sys.exit().
"""

import importlib
import io
import sys
import unittest

options = globals()  # the caller defines the variables
if options["FOLDER"] not in sys.path:
    sys.path.insert(0, options["FOLDER"])
module = importlib.reload(importlib.import_module(options["MODULE"]))
report = io.StringIO()
suite = unittest.defaultTestLoader.loadTestsFromModule(module)
outcome = unittest.TextTestRunner(stream=report, verbosity=2).run(suite)
print(report.getvalue())
if not outcome.wasSuccessful():
    raise AssertionError(
        f"{len(outcome.failures)} failures, {len(outcome.errors)} errors"
    )
_result_ = {"run": outcome.testsRun}
