"""Tests for the way text from the client enters the code that FreeCAD runs."""

import ast
import re
from pathlib import Path

import pytest

import freecad_mcp

SOURCES = sorted(Path(freecad_mcp.__file__).parent.glob("**/*.py"))
OPEN_F_STRING = re.compile(r"""\bf(?:"[^"\n]*|'[^'\n]*)$""")


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: path.name)
def test_no_value_is_quoted_inside_a_generated_f_string(path: Path) -> None:
    """A name like ``{x}`` would be evaluated by FreeCAD as an expression.

    ``f"Not found: {name!r}"`` in generated code puts the text of the client in
    the source of another f-string. It must be ``"Not found: " + repr({name!r})``.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    wrong = [
        f"{path.name}:{after.lineno}"
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for before, after in zip(node.values, node.values[1:], strict=False)
        if isinstance(after, ast.FormattedValue)
        and isinstance(before, ast.Constant)
        and OPEN_F_STRING.search(str(before.value))
    ]
    assert not wrong
