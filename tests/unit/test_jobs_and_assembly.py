"""Tests for jobs, payloads, assembly and fabrication tools, and the CLI."""
# ruff: noqa: ARG001, ARG005, S106 - doubles of the bridge's XML-RPC signatures

import ast
import asyncio
import sys
import threading
import xmlrpc.server
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp import cli
from freecad_mcp.bridge.base import ExecutionResult, JobInfo
from freecad_mcp.bridge.xmlrpc import XmlRpcBridge
from freecad_mcp.payloads import build_payload
from freecad_mcp.tools import register_all_tools
from freecad_mcp.utils.scripts import script_with_variables

ADDON = Path(__file__).parents[2] / "freecad/RobustMCPBridge/freecad_mcp_bridge"
PAYLOADS = [
    p.stem
    for p in (Path(cli.__file__).parent / "payloads").glob("*.py")
    if p.stem not in ("__init__", "common")
]


def outcome(result=None, **fields):
    """Return an execution result."""
    data = {"success": True, "stdout": "", "stderr": "", "execution_time_ms": 1.0}
    return ExecutionResult(result=result, **{**data, **fields})


@pytest.fixture
def bridge():
    """Return a bridge double."""
    return AsyncMock()


@pytest.fixture
def tools(bridge, monkeypatch, tmp_path):
    """Return every tool, unsafe ones included, with a workspace."""
    monkeypatch.setenv("FREECAD_WORKSPACE_ROOT", str(tmp_path))
    registered = {}

    def tool(name=None):
        def wrapper(func):
            registered[name or func.__name__] = func
            return func

        return wrapper

    mcp = MagicMock()
    mcp.tool = tool
    register_all_tools(mcp, AsyncMock(return_value=bridge), enable_unsafe_tools=True)
    return registered


@pytest.fixture
def plugin(monkeypatch):
    """Return the addon's server, outside FreeCAD and not started."""
    monkeypatch.syspath_prepend(str(ADDON))
    for name in ("server", "auth"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import server

    instance = server.FreecadMCPPlugin()
    instance._bridge_token = "t"  # noqa: S105
    return instance


class TestBridgeJobs:
    def test_request_that_timed_out_in_the_queue_does_not_run(self, plugin):
        """The client was told that it failed, so it must not run later."""
        result = plugin._execute_via_queue("raise SystemError", 1)
        assert result["error_type"] == "TimeoutError"
        assert "did not run" in result["error_message"]
        plugin._execute_code_sync = MagicMock()
        plugin._process_queue()
        plugin._execute_code_sync.assert_not_called()

    def test_running_request_is_not_reported_as_cancelled(self, plugin):
        """Code that already began cannot be stopped, and the error says so."""
        release = threading.Event()
        plugin._execute_code_sync = lambda code: release.wait(5) and {"success": True}
        worker = threading.Timer(0.02, plugin._process_queue)
        worker.start()
        result = plugin._execute_via_queue("pass", 200)
        release.set()
        worker.join()
        assert "may still finish" in result["error_message"]

    def test_life_of_a_job(self, plugin):
        job_id = plugin.start_job("print('hi')\n_result_ = {1: 2**40}", "demo")
        assert plugin.get_job(job_id)["state"] == "queued"
        plugin._process_queue()
        job = plugin.get_job(job_id)
        assert (job["state"], job["label"], job["stdout"]) == (
            "succeeded",
            "demo",
            "hi\n",
        )
        info = JobInfo.from_wire(job_id, job)
        assert info.result == {"1": 2**40}
        assert info.finished

    def test_sys_exit_fails_the_job_and_nothing_else(self, plugin):
        first, second = plugin.start_job("raise SystemExit(1)"), plugin.start_job("")
        plugin._process_queue()
        assert plugin.get_job(first)["error_type"] == "SystemExit"
        assert plugin.get_job(second)["state"] == "succeeded"

    def test_nothing_starts_in_the_middle_of_a_job(self, plugin):
        seen = []

        def execute(code):
            seen.append(code)
            plugin._process_queue()  # what a Qt event loop inside a job does
            return {"success": True}

        plugin._execute_code_sync = execute
        plugin.start_job("a")
        plugin.start_job("b")
        started = []
        original = plugin._request_queue.get_nowait

        def get_nowait():
            started.append(len(seen))
            return original()

        plugin._request_queue.get_nowait = get_nowait
        plugin._process_queue()
        assert seen == ["a", "b"]
        assert started == [0, 1]

    def test_finished_jobs_are_forgotten_in_order(self, plugin, monkeypatch):
        monkeypatch.setattr("server.MAX_FINISHED_JOBS", 2)
        ids = []
        for _ in range(5):
            ids.append(plugin.start_job(""))
            plugin._process_queue()
        assert [j["job_id"] for j in plugin.list_jobs()] == ids[2:]
        assert JobInfo.from_wire(ids[0], plugin.get_job(ids[0])).state == "unknown"

    def test_jobs_need_the_token(self, plugin):
        with pytest.raises(Exception, match="Authentication"):
            plugin._xmlrpc_start_job("", "", "wrong")
        assert plugin._xmlrpc_start_job("", "", "t")["job_id"]
        reply = asyncio.run(
            plugin._process_jsonrpc_request({"id": 1, "method": "list_jobs"})
        )
        assert "error" in reply

    def test_jobs_over_json_rpc(self, plugin):
        def call(method, **params):
            request = {"id": 1, "method": method, "params": {"token": "t", **params}}
            return asyncio.run(plugin._process_jsonrpc_request(request))["result"]

        job_id = call("start_job", code="_result_ = 1")["job_id"]
        plugin._process_queue()
        assert call("get_job", job_id=job_id)["result_json"] == "1"


class TestXmlRpcClient:
    @pytest.fixture
    def serve(self):
        """Serve functions over XML-RPC and return a bridge to them."""
        servers = []

        def start(**functions):
            server = xmlrpc.server.SimpleXMLRPCServer(
                ("localhost", 0), logRequests=False, allow_none=True
            )
            for name, function in {"ping": lambda: {"pong": True}, **functions}.items():
                server.register_function(function, name)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            servers.append(server)
            return XmlRpcBridge(port=server.server_address[1], token="t")

        yield start
        for server in servers:
            server.shutdown()
            server.server_close()

    async def test_start_and_get(self, serve):
        done = {"found": True, "state": "succeeded", "result_json": "[1]"}
        bridge = serve(
            start_job=lambda code, label, token: {"job_id": code + label + token},
            get_job=lambda job_id, token: done,
            list_jobs=lambda token: [{**done, "job_id": "a"}],
        )
        assert await bridge.start_job("x", "y") == "xyt"
        assert (await bridge.get_job("a")).result == [1]
        assert [j.job_id for j in await bridge.list_jobs()] == ["a"]

    async def test_outdated_bridge_says_so(self, serve):
        with pytest.raises(NotImplementedError, match="Update the Robust MCP Bridge"):
            await serve().start_job("x")

    async def test_silence_means_busy(self, serve, monkeypatch):
        release = threading.Event()
        monkeypatch.setattr("freecad_mcp.bridge.xmlrpc.JOB_QUERY_TIMEOUT", 0.2)
        bridge = serve(get_job=lambda job_id, token: release.wait(5))
        job = await bridge.get_job("a")
        release.set()
        assert (job.state, job.responsive) == ("running", False)

    async def test_long_timeout_reaches_the_server(self, serve):
        seen = []

        def execute(code, token, timeout_ms=0):
            seen.append(timeout_ms)
            return {"success": False, "error_message": "late"}

        bridge = serve(execute=execute)
        await bridge.connect()
        result = await bridge.execute_python("x", 90000)
        await bridge.execute_python("x")
        assert seen == [90000, 0]
        assert result.error_traceback == "late"

    async def test_old_bridge_without_timeout_argument(self, serve):
        bridge = serve(execute=lambda code, token: {"success": True, "result": 1})
        await bridge.connect()
        assert (await bridge.execute_python("x", 90000)).result == 1


class TestPayloads:
    @pytest.mark.parametrize("name", PAYLOADS)
    def test_is_a_self_contained_script(self, name):
        code = build_payload(name, {"text": 'it\'s "quoted" \\ {x}\n'})
        tree = ast.parse(code)
        imported = {
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        }
        assert not any(m.startswith("freecad_mcp") for m in imported)
        assert "_result_ = main(" in code.splitlines()[-1]


class TestJobTools:
    async def test_script_job(self, tools, bridge, tmp_path):
        bridge.start_job.return_value = "abc"
        script = tmp_path / "go.py"
        script.write_text("out.append((A, __file__))")
        job = await tools["start_python_job"](
            script_path=str(script), variables={"A": 1}
        )
        assert job == {"job_id": "abc", "state": "queued", "label": "go.py"}
        out: list[tuple[int, str]] = []
        exec(bridge.start_job.call_args.args[0], {"out": out})  # noqa: S102
        assert out == [(1, str(script))]

    async def test_needs_exactly_one_source(self, tools):
        with pytest.raises(ValueError, match="either"):
            await tools["start_python_job"]()

    def test_variables_are_names(self):
        with pytest.raises(ValueError, match="variable name"):
            script_with_variables("", {"a; import os": 1})

    async def test_wait_returns_when_time_runs_out(self, tools, bridge):
        bridge.get_job.return_value = JobInfo("a", "running", responsive=False)
        status = await tools["wait_for_job"]("a", timeout_s=0)
        assert status["state"] == "running"
        assert "busy" in status["note"]

    async def test_status_of_a_failure(self, tools, bridge):
        bridge.get_job.return_value = JobInfo("a", "failed", error_traceback="boom")
        bridge.list_jobs.return_value = [JobInfo("a", "failed")]
        assert (await tools["get_job_status"]("a"))["error"] == "boom"
        assert (await tools["list_jobs"]())[0]["state"] == "failed"

    def test_arbitrary_code_jobs_are_opt_in(self):
        from freecad_mcp.server import mcp

        registered = set(mcp._tool_manager._tools)
        assert "start_python_job" not in registered
        assert {"get_job_status", "check_interferences"} <= registered


class TestAssemblyTools:
    async def test_foreground_and_background(self, tools, bridge):
        bridge.execute_python.return_value = outcome({"clean": True})
        assert (await tools["check_interferences"]())["clean"]
        bridge.start_job.return_value = "abc"
        job = await tools["check_interferences"](background=True)
        assert job["job_id"] == "abc"

    async def test_timeout_suggests_a_job(self, tools, bridge):
        bridge.execute_python.return_value = outcome(
            success=False, error_type="TimeoutError"
        )
        with pytest.raises(ValueError, match="background=True"):
            await tools["get_parts_list"]()

    async def test_failure_shows_the_traceback(self, tools, bridge):
        bridge.execute_python.return_value = outcome(
            success=False, error_traceback="Object not found: x"
        )
        with pytest.raises(ValueError, match="Object not found"):
            await tools["check_interferences"](["x"])

    @pytest.mark.parametrize(
        ("tool", "args"),
        [
            ("export_verified_step", {"file_path": "/elsewhere/a.step"}),
            ("get_parts_list", {"csv_path": "/elsewhere/a.csv"}),
            ("check_interferences", {"accepted_pairs": [["a"]]}),
            (
                "check_motion_clearance",
                {"moving": ["a"], "axis_point": [0, 0, 0], "direction": [0, 0, 1],
                 "start": 0, "stop": 1, "step": 0},
            ),
            ("render_views", {"output_dir": ".", "views": []}),
            ("render_views", {"output_dir": ".", "views": [{"name": "../a"}]}),
        ],
    )  # fmt: skip
    async def test_bad_input_never_reaches_freecad(self, tools, bridge, tool, args):
        with pytest.raises(ValueError):
            await tools[tool](**args)
        bridge.execute_python.assert_not_called()

    @pytest.mark.parametrize(
        "change",
        [
            {"groups": []},
            {"groups": [{"name": "a"}, {"name": "b"}]},
            {"groups": [{"name": "a", "motion": {"type": "fly"}}]},
            {"groups": [{"name": "a", "motion": {"type": "rotate"}}]},
            {"control": {"min": 1, "max": 0}},
        ],
    )
    async def test_viewer_checks_before_the_slow_part(
        self, tools, bridge, tmp_path, change
    ):
        args = {"groups": [{"name": "a"}], "title": "t", **change}
        with pytest.raises(ValueError):
            await tools["export_html_viewer"](str(tmp_path / "v.html"), **args)
        bridge.execute_python.assert_not_called()

    async def test_viewer_sends_the_library(self, tools, bridge, tmp_path):
        bridge.execute_python.return_value = outcome({"success": True})
        await tools["export_html_viewer"](
            str(tmp_path / "v.html"), [{"name": "a"}], "t", {"min": 0, "max": 9}
        )
        assert "Three.js Authors" in bridge.execute_python.call_args.args[0]

    async def test_renders_and_sweep_run(self, tools, bridge, tmp_path):
        bridge.execute_python.return_value = outcome({"success": True})
        assert await tools["render_views"](str(tmp_path), [{"name": "a"}])
        assert await tools["check_motion_clearance"](["a"], [0, 0, 0], [0, 0, 1], 0, 10)
        assert await tools["export_verified_step"](str(tmp_path / "a.step"))


class TestFabricationTools:
    async def test_dxf_round_trip(self, tools, tmp_path):
        path = str(tmp_path / "a.dxf")
        piece = {"label": "a", "size": [20, 10], "holes": [{"center": [5, 5], "diameter": 3}]}  # fmt: skip
        report = await tools["create_cut_dxf"](path, [piece])
        assert report == await tools["inspect_dxf"](path)
        image = await tools["preview_dxf"](path, str(tmp_path / "a.png"))
        assert image.data.startswith(b"\x89PNG")
        assert (tmp_path / "a.png").exists()

    async def test_face(self, tools, bridge, tmp_path):
        square = [(0, 0), (9, 0), (9, 9), (0, 9)]
        ends = zip(square, [*square[1:], square[0]], strict=True)
        bridge.execute_python.return_value = outcome(
            {
                "face": "Face1",
                "label": "Panel",
                "normal": [0, 0, 1],
                "outline": [{"type": "line", "start": a, "end": b} for a, b in ends],
                "openings": [],
                "holes": [{"center": (4, 4), "diameter": 2, "depth": 5}],
                "approximated_curves": 0,
            }
        )
        report = await tools["export_face_dxf"]("p", str(tmp_path / "a.dxf"))
        assert report["face"] == "Face1"
        assert report["layers"]["HOLE_D2_P5"] == 1

    async def test_flat_pattern_and_template(self, tools, tmp_path):
        flat = await tools["calculate_flat_pattern"]([20, 50], [90], 1.5, 1.5)
        assert flat["length_mm"] == pytest.approx(67.299, abs=1e-3)
        report = await tools["create_drill_template"](
            str(tmp_path / "t.pdf"),
            {"title": "t", "size": [300, 100]},
            str(tmp_path / "a4.pdf"),
        )
        assert report["a4_pages"] == 2

    async def test_workspace_is_enforced(self, tools):
        with pytest.raises(ValueError, match="outside workspace"):
            await tools["create_cut_dxf"]("/elsewhere/a.dxf", [{"size": [1, 1]}])


class TestCli:
    @pytest.fixture
    def fake(self, monkeypatch, bridge):
        bridge.ping.return_value = 1.0
        monkeypatch.setattr(cli, "make_bridge", lambda: bridge)
        monkeypatch.setattr(cli, "POLL_INTERVAL_S", 0)
        return bridge

    def test_exec(self, fake, tmp_path, capsys):
        script = tmp_path / "a.py"
        script.write_text("pass")
        fake.execute_python.return_value = outcome({"ñ": 1}, stdout="hi\n")
        assert cli.main(["exec", str(script), "A=b=c", "--timeout", "5"]) == 0
        code, timeout = fake.execute_python.call_args.args
        assert "A = 'b=c'" in code
        assert timeout == 5000
        assert capsys.readouterr().out == 'hi\n{\n  "ñ": 1\n}\n'

    def test_job_follows_to_the_end(self, fake, tmp_path, capsys):
        script = tmp_path / "a.py"
        script.write_text("pass")
        fake.start_job.return_value = "abc"
        fake.get_job.side_effect = [
            JobInfo("abc", "running"),
            JobInfo("abc", "failed", error_traceback="boom"),
        ]
        assert cli.main(["job", str(script)]) == 1
        assert "boom" in capsys.readouterr().err
        assert cli.main(["job", str(script), "--detach"]) == 0

    def test_job_notices_that_freecad_closed(self, fake, capsys):
        fake.get_job.side_effect = ConnectionRefusedError("refused")
        assert cli.main(["wait", "abc"]) == 1
        assert "FreeCAD closed" in capsys.readouterr().err

    def test_job_time_limit(self, fake, capsys):
        fake.get_job.side_effect = None
        fake.get_job.return_value = JobInfo("abc", "running")
        assert cli.main(["wait", "abc", "--timeout", "0"]) == 1
        assert "freecad-bridge wait abc" in capsys.readouterr().err

    def test_ping_jobs_and_running_launch(self, fake, capsys):
        fake.list_jobs.return_value = [JobInfo("abc", "running", "demo")]
        assert cli.main(["ping"]) == cli.main(["jobs"]) == cli.main(["launch"]) == 0
        assert "demo" in capsys.readouterr().out

    def test_no_bridge(self, fake, capsys):
        fake.connect.side_effect = ConnectionError
        assert cli.main(["ping"]) == 1
        assert "freecad-bridge launch" in capsys.readouterr().err

    def test_bad_arguments(self, fake, tmp_path):
        assert cli.main(["exec", str(tmp_path / "missing.py")]) == 1
        (tmp_path / "a.py").write_text("")
        assert cli.main(["exec", str(tmp_path / "a.py"), "novalue"]) == 1

    def test_finds_freecad_and_the_startup_script(self, monkeypatch, tmp_path):
        monkeypatch.setenv("FREECAD_BINARY", str(tmp_path / "missing"))
        with pytest.raises(cli.CliError, match="does not exist"):
            cli.find_freecad()
        monkeypatch.delenv("FREECAD_BINARY")
        monkeypatch.setenv("PATH", str(tmp_path))
        with pytest.raises(cli.CliError, match="FREECAD_BINARY"):
            cli.find_freecad()
        assert cli.find_startup_script().name == "startup_bridge.py"

    def test_stop_only_closes_its_own(self, monkeypatch, tmp_path, capsys):
        path = tmp_path / "cli.pid"
        monkeypatch.setattr(cli, "state_file", lambda: path)
        assert cli.main(["stop"]) == 1
        path.write_text("999999999")  # reused or gone: not our command line
        killed = MagicMock()
        monkeypatch.setattr(cli.os, "killpg", killed)
        assert cli.main(["stop"]) == 0
        killed.assert_not_called()
        assert "already closed" in capsys.readouterr().out
