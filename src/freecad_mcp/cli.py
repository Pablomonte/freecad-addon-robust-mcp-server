"""Command line client for the bridge running inside FreeCAD.

Runs scripts in a FreeCAD session without an MCP client: from a terminal, a
Makefile or an agent's shell. It opens FreeCAD with the bridge, runs short code,
and follows long jobs to the end::

    freecad-bridge launch
    freecad-bridge exec script.py NAME=value
    freecad-bridge job regenerate.py FOLDER=$PWD --timeout 900
    freecad-bridge stop
"""

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import signal
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from typing import Any

from freecad_mcp.bridge.base import JobInfo
from freecad_mcp.bridge.xmlrpc import XmlRpcBridge
from freecad_mcp.config import get_config
from freecad_mcp.utils.scripts import script_with_variables

STARTUP_SCRIPT = "startup_bridge.py"
LAUNCH_TIMEOUT_S = 180
STOP_TIMEOUT_S = 20
POLL_INTERVAL_S = 1.0
# Where the addon lives: this repository, or FreeCAD's addon folders
_BRIDGE_FOLDER = Path("freecad/RobustMCPBridge/freecad_mcp_bridge")
_REPOSITORY = Path(__file__).resolve().parents[2]
_ADDON_FOLDERS = (
    "~/.local/share/FreeCAD",
    "~/.local/share/FreeCAD/v1-1",
    "~/.FreeCAD",
    "~/Library/Application Support/FreeCAD",
    "~/AppData/Roaming/FreeCAD",
)


class CliError(RuntimeError):
    """An error to show without a traceback."""


def state_file() -> Path:
    """Return the file that remembers the FreeCAD opened by `launch`."""
    return (
        Path.home() / ".config" / "freecad-mcp" / f"cli-{get_config().xmlrpc_port}.pid"
    )


def find_freecad() -> str:
    """Return the FreeCAD executable.

    Raises:
        CliError: If it is neither in FREECAD_BINARY nor in the PATH.
    """
    configured = os.environ.get("FREECAD_BINARY")
    if configured:
        if not Path(configured).expanduser().is_file():
            raise CliError(f"FREECAD_BINARY does not exist: {configured}")
        return str(Path(configured).expanduser())
    for name in ("freecad", "FreeCAD"):
        found = shutil.which(name)
        if found:
            return found
    raise CliError("FreeCAD not found: set FREECAD_BINARY (an AppImage works too)")


def find_startup_script() -> Path:
    """Return the script that starts the bridge inside FreeCAD.

    Raises:
        CliError: If the addon is not found.
    """
    configured = os.environ.get("FREECAD_BRIDGE_STARTUP")
    candidates = [Path(configured).expanduser()] if configured else []
    candidates.append(_REPOSITORY / _BRIDGE_FOLDER / STARTUP_SCRIPT)
    for folder in _ADDON_FOLDERS:
        mods = Path(folder).expanduser() / "Mod"
        candidates += sorted(mods.glob(f"*/{_BRIDGE_FOLDER}/{STARTUP_SCRIPT}"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise CliError(
        f"{STARTUP_SCRIPT} not found: install the Robust MCP Bridge addon or set "
        "FREECAD_BRIDGE_STARTUP"
    )


def parse_variables(pairs: list[str]) -> dict[str, str]:
    """Turn ``NAME=value`` arguments into a dictionary."""
    variables = {}
    for pair in pairs:
        name, separator, value = pair.partition("=")
        if not separator:
            raise CliError(f"Expected NAME=value, got {pair!r}")
        variables[name] = value
    return variables


def read_script(path: str, variables: dict[str, str]) -> str:
    """Return the code of a script (``-`` is the standard input) and its variables."""
    if path == "-":
        return script_with_variables(sys.stdin.read(), variables)
    script = Path(path).resolve()
    if not script.is_file():
        raise CliError(f"The script does not exist: {path}")
    code = script.read_text(encoding="utf-8")
    return script_with_variables(code, {"__file__": str(script), **variables})


def make_bridge() -> XmlRpcBridge:
    """Return a bridge with the same settings as the MCP server."""
    config = get_config()
    return XmlRpcBridge(host=config.socket_host, port=config.xmlrpc_port)


async def connect() -> XmlRpcBridge:
    """Return a connected bridge.

    Raises:
        CliError: If nothing answers.
    """
    bridge = make_bridge()
    try:
        await bridge.connect()
    except ConnectionError as e:
        raise CliError(
            "The bridge does not answer. Open FreeCAD with: freecad-bridge launch"
        ) from e
    return bridge


async def answers() -> bool:
    """Tell whether the bridge answers."""
    with contextlib.suppress(CliError):
        await connect()
        return True
    return False


def show(stdout: str, stderr: str, result: Any) -> None:
    """Print the output of a script and its result as JSON."""
    sys.stdout.write(stdout)
    sys.stderr.write(stderr)
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


# Commands -------------------------------------------------------------------------


async def ping(_args: argparse.Namespace) -> int:
    """Check that the bridge answers."""
    bridge = await connect()
    print(f"Bridge OK ({await bridge.ping():.0f} ms)")
    return 0


async def launch(_args: argparse.Namespace) -> int:
    """Open FreeCAD with its interface and the bridge, and wait for it."""
    if await answers():
        print("The bridge was already running")
        return 0
    command = [find_freecad(), str(find_startup_script())]
    process = subprocess.Popen(  # noqa: S603, ASYNC220  # nosec B603 - detached on purpose
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(process.pid))
    for _ in range(LAUNCH_TIMEOUT_S):
        if await answers():
            print(f"FreeCAD ready (PID {process.pid})")
            return 0
        if process.poll() is not None:
            raise CliError(f"FreeCAD ended with code {process.returncode}")
        await asyncio.sleep(1)
    raise CliError(f"The bridge does not answer after {LAUNCH_TIMEOUT_S} s")


async def stop(_args: argparse.Namespace) -> int:
    """Close the FreeCAD opened by `launch`, and no other.

    Killing by process name would also close the session the user works in.
    """
    path = state_file()
    if not path.exists():
        raise CliError("There is no FreeCAD opened by this command")
    group = int(path.read_text())
    path.unlink()
    if not hasattr(os, "killpg"):
        raise CliError("Not available on Windows: close the FreeCAD window")
    if not _is_ours(group):
        print("That FreeCAD was already closed")
        return 0
    for sign, wait in ((signal.SIGTERM, STOP_TIMEOUT_S), (signal.SIGKILL, 5)):
        os.killpg(group, sign)
        for _ in range(wait * 2):
            await asyncio.sleep(0.5)
            if not _is_ours(group):
                print("FreeCAD closed")
                return 0
    raise CliError(f"The process group {group} is still running")


def _is_ours(group: int) -> bool:
    """Tell whether the process group is alive and runs the startup script.

    The system reuses process numbers: check the command, not only the number.
    """
    listing = subprocess.run(  # nosec B603 B607
        ["ps", "-eo", "pgid=,stat=,args="],  # noqa: S607 - POSIX only
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    for line in listing.splitlines():
        pgid, state, command = [*line.split(None, 2), "", ""][:3]
        if int(pgid) == group and STARTUP_SCRIPT in command:
            return not state.startswith("Z")
    return False


async def execute(args: argparse.Namespace) -> int:
    """Run a short script and print its output and `_result_`."""
    bridge = await connect()
    code = read_script(args.script, parse_variables(args.variables))
    result = await bridge.execute_python(code, int(args.timeout * 1000))
    show(result.stdout, result.stderr, result.result)
    if not result.success:
        print(result.error_traceback or result.error_type, file=sys.stderr)
    return 0 if result.success else 1


async def job(args: argparse.Namespace) -> int:
    """Run a long script and follow it to the end."""
    bridge = await connect()
    code = read_script(args.script, parse_variables(args.variables))
    job_id = await bridge.start_job(code, Path(args.script).name)
    if args.detach:
        print(job_id)
        return 0
    return await _follow(bridge, job_id, args.timeout)


async def wait(args: argparse.Namespace) -> int:
    """Follow a job started before."""
    return await _follow(await connect(), args.job_id, args.timeout)


async def _follow(bridge: XmlRpcBridge, job_id: str, timeout_s: float) -> int:
    """Wait for a job and print how it ended."""
    limit = time.monotonic() + timeout_s
    while True:
        try:
            status = await bridge.get_job(job_id)
        except ConnectionError as e:
            # Without this the client would wait until its own time limit
            raise CliError(f"FreeCAD closed while the job was running: {e}") from e
        except OSError as e:
            raise CliError(f"FreeCAD closed while the job was running: {e}") from e
        if status.finished:
            return _report(status)
        if time.monotonic() >= limit:
            raise CliError(
                f"Not finished after {timeout_s:g} s; it goes on in FreeCAD. "
                f"Follow it with: freecad-bridge wait {job_id}"
            )
        await asyncio.sleep(POLL_INTERVAL_S)


def _report(status: JobInfo) -> int:
    """Print the outcome of a finished job."""
    show(status.stdout, status.stderr, status.result)
    if status.state == "succeeded":
        print(f"Job finished in {status.elapsed_s:g} s", file=sys.stderr)
        return 0
    print(status.error_traceback or status.error_message, file=sys.stderr)
    return 1


async def jobs(_args: argparse.Namespace) -> int:
    """List the jobs of this FreeCAD session."""
    for status in await (await connect()).list_jobs():
        print(
            f"{status.job_id}  {status.state:<9}  {status.elapsed_s:>7.1f} s  {status.label}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the command line parser."""
    parser = argparse.ArgumentParser(
        prog="freecad-bridge",
        description="Run scripts in a FreeCAD session through the Robust MCP Bridge",
        epilog=(
            "FREECAD_BINARY: FreeCAD executable. FREECAD_XMLRPC_PORT: bridge port "
            "(9875). FREECAD_BRIDGE_STARTUP: path of startup_bridge.py."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler: Any) -> argparse.ArgumentParser:
        text = (handler.__doc__ or "").splitlines()[0]
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(handler=handler)
        return command

    add("ping", ping)
    add("launch", launch)
    add("stop", stop)
    for name, handler, seconds in (("exec", execute, 30), ("job", job, 900)):
        command = add(name, handler)
        command.add_argument("script", help="Python file, or - for the standard input")
        command.add_argument(
            "variables", nargs="*", metavar="NAME=value", help="text variables"
        )
        command.add_argument("--timeout", type=float, default=seconds, help="seconds")
        if name == "job":
            command.add_argument(
                "--detach", action="store_true", help="print the job id and return"
            )
    command = add("wait", wait)
    command.add_argument("job_id")
    command.add_argument("--timeout", type=float, default=900, help="seconds")
    add("jobs", jobs)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command line client."""
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(args.handler(args))
    except (CliError, ValueError, NotImplementedError) as e:
        print(f"freecad-bridge: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
