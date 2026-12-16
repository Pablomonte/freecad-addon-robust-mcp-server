"""Background job tools for FreeCAD Robust MCP Server.

A request waits 30 seconds for its answer. Regenerating, exporting or checking a
real assembly takes minutes, and the code keeps running in FreeCAD after the
client gives up. Jobs separate starting the work from asking about it.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from freecad_mcp.bridge.base import JobInfo
from freecad_mcp.config import get_config
from freecad_mcp.utils.paths import validate_workspace_path
from freecad_mcp.utils.scripts import script_with_variables

POLL_INTERVAL_S = 1.0
MAX_WAIT_S = 300.0


def describe_job(job: JobInfo) -> dict[str, Any]:
    """Return what the client needs to know about a job in its current state."""
    info: dict[str, Any] = {
        "job_id": job.job_id,
        "label": job.label,
        "state": job.state,
        "elapsed_s": job.elapsed_s,
    }
    if not job.responsive:
        info["note"] = (
            "FreeCAD did not answer: it is busy inside a single long operation. "
            "Ask again later."
        )
    if job.finished:
        info["result"] = job.result
        info["stdout"] = job.stdout
        info["stderr"] = job.stderr
    if job.state in {"failed", "unknown"}:
        info["error_type"] = job.error_type
        info["error"] = job.error_traceback or job.error_message
    return info


async def run_code(
    bridge: Any,
    code: str,
    label: str,
    background: bool,
    timeout_ms: int = 30000,
) -> dict[str, Any]:
    """Run code now, or start it as a job and return its identifier.

    Args:
        bridge: Active bridge.
        code: Python code that assigns a dictionary to `_result_`.
        label: Description of the job, also used in the error message.
        background: Whether to return without waiting.
        timeout_ms: How long to wait when not in background.

    Returns:
        The result of the code, or ``job_id`` and ``state``.

    Raises:
        ValueError: If the code fails or does not finish in time.
    """
    if background:
        job_id = await bridge.start_job(code, label)
        return {"job_id": job_id, "state": "queued", "label": label}
    result = await bridge.execute_python(code, timeout_ms)
    if result.success:
        return result.result
    if result.error_type == "TimeoutError":
        msg = (
            f"{label}: not finished after {timeout_ms / 1000:g} s and still running "
            "in FreeCAD. Wait for it to end and repeat with background=True."
        )
        raise ValueError(msg)
    raise ValueError(
        result.error_traceback or result.stderr or f"{label}: unknown error"
    )


def register_job_tools(
    mcp: Any,
    get_bridge: Callable[[], Awaitable[Any]],
    *,
    enable_unsafe_tools: bool = False,
) -> None:
    """Register background job tools with the Robust MCP Server.

    Args:
        mcp: The FastMCP (Robust MCP Server) instance.
        get_bridge: Async function to get the active bridge.
        enable_unsafe_tools: Whether to register arbitrary Python execution.
    """

    def unsafe_tool(func: Any) -> Any:
        """Register an unsafe tool only after an explicit server opt-in."""
        if enable_unsafe_tools:
            return mcp.tool()(func)
        return func

    @unsafe_tool
    async def start_python_job(
        code: str | None = None,
        script_path: str | None = None,
        variables: dict[str, Any] | None = None,
        label: str = "",
    ) -> dict[str, Any]:
        """Start Python code in FreeCAD without waiting for it to finish.

        Use it for anything over a few seconds: regenerating a model with its
        script, exporting, batch checks. Follow it with `get_job_status` or
        `wait_for_job`.

        The code runs on FreeCAD's main thread, after the requests already
        queued, and the interface does not respond meanwhile. Rules:

        - Assign `_result_` to return data; printed text comes back too.
        - Do not close FreeCAD's main window: the bridge goes with it.
        - `FreeCAD`, `App`, `FreeCADGui` and `Gui` are defined; import the rest.
        - To import a generator script, add its folder to `sys.path` and call
          `importlib.reload`: FreeCAD keeps the version of the first import.

        Args:
            code: Python code to run. Give this or `script_path`.
            script_path: Python file readable by the MCP server.
            variables: Values defined before the code runs.
            label: Description shown in `list_jobs`.

        Returns:
            Dictionary with `job_id` and `state`.
        """
        if (code is None) == (script_path is None):
            raise ValueError("Give either code or script_path")
        if script_path is not None:
            path = validate_workspace_path(
                script_path,
                allowed_extensions={".py", ".fcmacro"},
                must_exist=True,
                workspace_root=get_config().workspace_root,
            )
            code = path.read_text(encoding="utf-8")
            label = label or path.name
            variables = {"__file__": str(path), **(variables or {})}
        bridge = await get_bridge()
        return await run_code(
            bridge, script_with_variables(code or "", variables), label, True
        )

    @mcp.tool()
    async def get_job_status(job_id: str) -> dict[str, Any]:
        """Get the state of a background job, with its result once finished.

        Args:
            job_id: Identifier returned when the job was started.

        Returns:
            Dictionary with:
                - state: queued, running, succeeded, failed or unknown
                - elapsed_s: Seconds running
                - result, stdout, stderr: Once finished
                - error: Traceback, if it failed
        """
        bridge = await get_bridge()
        return describe_job(await bridge.get_job(job_id))

    @mcp.tool()
    async def wait_for_job(job_id: str, timeout_s: float = 60.0) -> dict[str, Any]:
        """Wait for a background job to finish.

        Args:
            job_id: Identifier returned when the job was started.
            timeout_s: Longest wait, up to 300 seconds. The job goes on after it.

        Returns:
            The same as `get_job_status`; if the time ran out, `state` is still
            queued or running.
        """
        bridge = await get_bridge()
        limit = time.monotonic() + min(timeout_s, MAX_WAIT_S)
        while True:
            job = await bridge.get_job(job_id)
            if job.finished or time.monotonic() >= limit:
                return describe_job(job)
            await asyncio.sleep(POLL_INTERVAL_S)

    @mcp.tool()
    async def list_jobs() -> list[dict[str, Any]]:
        """List the background jobs known to FreeCAD, oldest first.

        Returns:
            One dictionary per job, with `job_id`, `label`, `state` and
            `elapsed_s`. Ask for a result with `get_job_status`.
        """
        bridge = await get_bridge()
        return [
            {
                "job_id": job.job_id,
                "label": job.label,
                "state": job.state,
                "elapsed_s": job.elapsed_s,
            }
            for job in await bridge.list_jobs()
        ]
