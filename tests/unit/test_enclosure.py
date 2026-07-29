"""Tests for enclosure tools."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp.bridge.base import ExecutionResult
from freecad_mcp.tools.enclosure import register_enclosure_tools


class TestEnclosureTools:
    """Tests for enclosure tool registration and behaviour."""

    @pytest.fixture
    def mock_mcp(self):
        """Create a mock MCP server that captures tool registrations."""
        mcp = MagicMock()
        mcp._registered_tools = {}

        def tool_decorator():
            def wrapper(func):
                mcp._registered_tools[func.__name__] = func
                return func

            return wrapper

        mcp.tool = tool_decorator
        return mcp

    @pytest.fixture
    def mock_bridge(self):
        """Create a mock FreeCAD bridge."""
        return AsyncMock()

    @pytest.fixture
    def register_tools(self, mock_mcp, mock_bridge):
        """Register enclosure tools and return registered functions."""

        async def get_bridge():
            return mock_bridge

        register_enclosure_tools(mock_mcp, get_bridge)
        return mock_mcp._registered_tools

    @pytest.mark.asyncio
    async def test_create_project_enclosure(self, register_tools, mock_bridge):
        """create_project_enclosure should return metadata for the shell and lid."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "enclosure": "Enclosure",
                    "lid": "Enclosure_Lid",
                    "outer_width": 64.0,
                    "outer_height": 44.0,
                    "outer_depth": 32.0,
                    "volume": 15000.0,
                    "valid": True,
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        create_project_enclosure = register_tools["create_project_enclosure"]
        result = await create_project_enclosure(
            inner_width=60.0,
            inner_height=40.0,
            inner_depth=30.0,
            wall_thickness=2.0,
        )

        assert result["enclosure"] == "Enclosure"
        assert result["lid"] == "Enclosure_Lid"
        assert result["outer_width"] == 64.0
        assert result["outer_height"] == 44.0
        assert result["outer_depth"] == 32.0
        assert result["valid"] is True
        mock_bridge.execute_python.assert_called_once()

    @pytest.mark.asyncio
    async def test_create_project_enclosure_without_lid(
        self, register_tools, mock_bridge
    ):
        """create_project_enclosure should support lid-less enclosures."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "enclosure": "Box",
                    "lid": None,
                    "outer_width": 14.0,
                    "outer_height": 14.0,
                    "outer_depth": 7.0,
                    "volume": 500.0,
                    "valid": True,
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        create_project_enclosure = register_tools["create_project_enclosure"]
        result = await create_project_enclosure(
            inner_width=10.0,
            inner_height=10.0,
            inner_depth=5.0,
            wall_thickness=2.0,
            include_lid=False,
        )

        assert result["lid"] is None
        assert result["enclosure"] == "Box"

    @pytest.mark.asyncio
    async def test_create_project_enclosure_failure(self, register_tools, mock_bridge):
        """create_project_enclosure should raise on execution failure."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=False,
                result=None,
                stdout="",
                stderr="Something went wrong",
                execution_time_ms=1.0,
                error_traceback="Traceback...",
            )
        )

        create_project_enclosure = register_tools["create_project_enclosure"]
        with pytest.raises(ValueError, match="Failed to create project enclosure"):
            await create_project_enclosure(10.0, 10.0, 5.0)

    def test_tool_registered(self, register_tools):
        """create_project_enclosure should be registered."""
        assert "create_project_enclosure" in register_tools
