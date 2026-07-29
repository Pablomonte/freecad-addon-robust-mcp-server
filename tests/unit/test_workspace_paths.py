"""Tests for workspace path sandboxing utilities."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp.utils.paths import PathValidationError, validate_workspace_path


class TestValidateWorkspacePath:
    """Unit tests for validate_workspace_path."""

    def test_allowed_inside_workspace(self, tmp_path):
        """A regular file inside the workspace with an allowed extension passes."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        file_path = workspace / "model.step"
        file_path.write_text("dummy")

        result = validate_workspace_path(
            str(file_path),
            allowed_extensions={".step"},
            must_exist=True,
            workspace_root=workspace,
        )
        assert result == file_path.resolve()

    def test_rejects_outside_workspace(self, tmp_path):
        """A file outside the configured workspace is rejected."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        outside = tmp_path / "outside.step"
        outside.write_text("dummy")

        with pytest.raises(PathValidationError, match="outside workspace"):
            validate_workspace_path(
                str(outside),
                allowed_extensions={".step"},
                must_exist=True,
                workspace_root=workspace,
            )

    def test_rejects_directory_traversal(self, tmp_path):
        """Path escaping via '..' is rejected after resolving."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        target = tmp_path / "secret.step"
        target.write_text("dummy")
        traversal = workspace / ".." / "secret.step"

        with pytest.raises(PathValidationError, match="outside workspace"):
            validate_workspace_path(
                str(traversal),
                allowed_extensions={".step"},
                must_exist=True,
                workspace_root=workspace,
            )

    def test_rejects_symlink_escape(self, tmp_path):
        """A symlink inside the workspace that points outside is rejected."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        outside = tmp_path / "real.step"
        outside.write_text("dummy")
        symlink = workspace / "link.step"
        symlink.symlink_to(outside)

        with pytest.raises(PathValidationError, match="outside workspace"):
            validate_workspace_path(
                str(symlink),
                allowed_extensions={".step"},
                must_exist=True,
                workspace_root=workspace,
            )

    def test_rejects_disallowed_extension(self, tmp_path):
        """A file with an extension not in the allowlist is rejected."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        file_path = workspace / "model.exe"
        file_path.write_text("dummy")

        with pytest.raises(PathValidationError, match="Disallowed extension"):
            validate_workspace_path(
                str(file_path),
                allowed_extensions={".step"},
                must_exist=True,
                workspace_root=workspace,
            )

    def test_extension_case_insensitive(self, tmp_path):
        """Extension matching is case-insensitive."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        file_path = workspace / "model.STEP"
        file_path.write_text("dummy")

        result = validate_workspace_path(
            str(file_path),
            allowed_extensions={".step"},
            must_exist=True,
            workspace_root=workspace,
        )
        assert result == file_path.resolve()

    def test_must_exist_missing_file(self, tmp_path):
        """When must_exist is True, a missing file is rejected."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        missing = workspace / "missing.step"

        with pytest.raises(PathValidationError, match="File not found"):
            validate_workspace_path(
                str(missing),
                allowed_extensions={".step"},
                must_exist=True,
                workspace_root=workspace,
            )

    def test_must_exist_false_accepts_missing(self, tmp_path):
        """When must_exist is False, a missing file with allowed extension passes."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        missing = workspace / "output.step"

        result = validate_workspace_path(
            str(missing),
            allowed_extensions={".step"},
            must_exist=False,
            workspace_root=workspace,
        )
        assert result == missing.resolve()

    def test_no_workspace_root_allows_any_location(self, tmp_path):
        """If workspace_root is None, only extension is enforced."""
        outside = tmp_path / "anywhere.step"
        outside.write_text("dummy")

        result = validate_workspace_path(
            str(outside),
            allowed_extensions={".step"},
            must_exist=True,
            workspace_root=None,
        )
        assert result == outside.resolve()


class TestToolPathValidation:
    """Tests that file-based tools apply the workspace policy."""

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
    def export_tools(self, mock_mcp, mock_bridge):
        """Register export tools and return the registered functions."""
        from freecad_mcp.tools.export import register_export_tools

        async def get_bridge():
            return mock_bridge

        register_export_tools(mock_mcp, get_bridge)
        return mock_mcp._registered_tools

    @pytest.mark.asyncio
    async def test_export_step_rejects_outside_workspace(
        self, export_tools, tmp_path, monkeypatch
    ):
        """export_step must raise before calling the bridge for a disallowed path."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        outside = tmp_path / "outside.step"
        outside.write_text("dummy")

        monkeypatch.setenv("FREECAD_WORKSPACE_ROOT", str(workspace))

        with pytest.raises(PathValidationError, match="outside workspace"):
            await export_tools["export_step"](file_path=str(outside))

    @pytest.mark.asyncio
    async def test_import_step_rejects_outside_workspace(
        self, export_tools, tmp_path, monkeypatch
    ):
        """import_step must reject paths outside the workspace."""
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        outside = tmp_path / "outside.step"
        outside.write_text("dummy")

        monkeypatch.setenv("FREECAD_WORKSPACE_ROOT", str(workspace))

        with pytest.raises(PathValidationError, match="outside workspace"):
            await export_tools["import_step"](file_path=str(outside))
