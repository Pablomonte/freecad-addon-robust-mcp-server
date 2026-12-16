"""Code that runs inside FreeCAD's interpreter.

FreeCAD bundles its own Python, where this package is not installed, so these
modules are never imported by FreeCAD: `build_payload` joins the shared helpers,
one payload and its parameters into a single script that travels through the
bridge. Keeping them as files (instead of f-strings inside the tools) lets the
linters read them and leaves braces and quotes alone.

Every payload defines ``main(params)`` and returns plain data.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

_HERE = Path(__file__).parent
_IMPORT_LINE = "from freecad_mcp.payloads.common import "


@cache
def _read(name: str) -> str:
    """Return the source of a payload module."""
    return (_HERE / f"{name}.py").read_text(encoding="utf-8")


def _without_common_import(source: str) -> str:
    """Drop the ``from ...common import (...)`` block: that code is inlined."""
    start = source.find(_IMPORT_LINE)
    if start < 0:
        return source
    end = source.index("\n", start)
    if source[start:end].rstrip().endswith("("):
        end = source.index(")", end) + 1
    return source[:start] + source[end:]


def build_payload(name: str, params: dict[str, Any]) -> str:
    """Return the script that runs a payload inside FreeCAD.

    Args:
        name: Payload module name, e.g. ``"interferences"``.
        params: JSON-serializable parameters for its ``main``.

    Returns:
        Python source that assigns ``main(params)`` to ``_result_``.
    """
    return "\n".join(
        [
            _read("common"),
            _without_common_import(_read(name)),
            "import json as _json",
            f"_result_ = main(_json.loads({json.dumps(params)!r}))",
        ]
    )
