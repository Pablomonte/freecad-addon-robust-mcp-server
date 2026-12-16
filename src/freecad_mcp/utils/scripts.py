"""Scripts sent to FreeCAD together with their variables."""

from typing import Any


def script_with_variables(code: str, variables: dict[str, Any] | None) -> str:
    """Return the code preceded by the assignment of its variables.

    Args:
        code: Python code.
        variables: Names and plain values to define.

    Raises:
        ValueError: If a name is not a valid identifier.
    """
    lines = []
    for name, value in (variables or {}).items():
        if not name.isidentifier():
            raise ValueError(f"Not a valid variable name: {name!r}")
        lines.append(f"{name} = {value!r}")
    name = (variables or {}).get("__file__", "<job>")
    # Compiled apart so that tracebacks show the lines of the script itself
    lines.append(f"exec(compile({code!r}, {name!r}, 'exec'))")
    return "\n".join(lines)
