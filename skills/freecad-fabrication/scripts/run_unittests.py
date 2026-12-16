"""Run unit tests that need FreeCAD. For `freecad-bridge job`.

Variables: FOLDER (folder of the tests), MODULE (test module).
`unittest.main()` is not an option: it calls sys.exit().
"""

import importlib
import io
import sys
import unittest

if FOLDER not in sys.path:  # noqa: F821
    sys.path.insert(0, FOLDER)  # noqa: F821
module = importlib.reload(importlib.import_module(MODULE))  # noqa: F821
report = io.StringIO()
suite = unittest.defaultTestLoader.loadTestsFromModule(module)
outcome = unittest.TextTestRunner(stream=report, verbosity=2).run(suite)
print(report.getvalue())
if not outcome.wasSuccessful():
    raise AssertionError(
        f"{len(outcome.failures)} failures, {len(outcome.errors)} errors"
    )
_result_ = {"run": outcome.testsRun}
