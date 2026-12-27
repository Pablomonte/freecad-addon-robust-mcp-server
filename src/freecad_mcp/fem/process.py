"""Find and run the external programs."""

import shutil
import subprocess  # nosec B404
from pathlib import Path


class FemError(ValueError):
    """An analysis that could not be completed, with a reason for the user."""


INSTALL_HINT = {
    "gmsh": "FREECAD_GMSH_PATH",
    "ccx": "FREECAD_CCX_PATH",
}


def find_program(name: str, configured: Path | None = None) -> str:
    """Return the path of ``gmsh`` or ``ccx``.

    Args:
        name: Name of the program.
        configured: Path from the configuration. PATH is searched if None.

    Raises:
        FemError: If the program is not installed.
    """
    found = shutil.which(str(configured) if configured else name)
    if found is None:
        raise FemError(
            f"{name} was not found on the machine of the MCP server. Install it "
            "(Debian and Ubuntu: sudo apt install gmsh calculix-ccx) or set "
            f"{INSTALL_HINT[name]} to its path."
        )
    return found


def run_program(command: list[str], folder: Path, timeout_s: float) -> str:
    """Run a program in a folder and return what it printed.

    Raises:
        FemError: If it fails or does not finish in time.
    """
    name = Path(command[0]).name
    try:
        done = subprocess.run(  # noqa: S603  # nosec B603
            command,
            cwd=folder,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise FemError(
            f"{name} did not finish in {timeout_s:g} s. Use a larger "
            "element_size_mm or a longer timeout_s."
        ) from exc
    output = done.stdout + done.stderr
    # Both programs may report an error and still return zero
    errors = [line.strip() for line in output.splitlines() if "error" in line.lower()]
    failed = [e for e in errors if e.startswith(("Error", "*ERROR"))]
    if done.returncode != 0 or failed:
        detail = "\n".join(failed or errors or output.splitlines()[-15:])
        raise FemError(f"{name} failed (code {done.returncode}):\n{detail[:2000]}")
    return output
