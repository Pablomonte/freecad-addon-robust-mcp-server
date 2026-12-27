"""Tests for validation tools module."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from freecad_mcp.bridge.base import ExecutionResult


class TestValidationTools:
    """Tests for validation tools."""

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
        """Register validation tools and return the registered functions."""
        from freecad_mcp.tools.validation import register_validation_tools

        async def get_bridge():
            return mock_bridge

        register_validation_tools(
            mock_mcp,
            get_bridge,
            enable_unsafe_tools=True,
        )
        return mock_mcp._registered_tools

    # ========== validate_object tests ==========

    @pytest.mark.asyncio
    async def test_validate_object_valid(self, register_tools, mock_bridge):
        """validate_object should return valid status for valid object."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": True,
                    "object_name": "Box",
                    "shape_valid": True,
                    "has_errors": False,
                    "state": [],
                    "recompute_needed": False,
                    "volume": 1000.0,
                    "area": 600.0,
                    "error_messages": [],
                    "warnings": [],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_object = register_tools["validate_object"]
        result = await validate_object("Box")

        assert result["valid"] is True
        assert result["object_name"] == "Box"
        assert result["shape_valid"] is True
        assert result["has_errors"] is False
        assert result["volume"] == 1000.0
        mock_bridge.execute_python.assert_called_once()

    @pytest.mark.asyncio
    async def test_validate_object_invalid_shape(self, register_tools, mock_bridge):
        """validate_object should detect invalid shape geometry."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": False,
                    "object_name": "BrokenBox",
                    "shape_valid": False,
                    "has_errors": False,
                    "state": [],
                    "recompute_needed": False,
                    "volume": 0.0,
                    "area": 0.0,
                    "error_messages": ["Shape geometry is invalid"],
                    "warnings": [],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_object = register_tools["validate_object"]
        result = await validate_object("BrokenBox")

        assert result["valid"] is False
        assert result["shape_valid"] is False
        assert "Shape geometry is invalid" in result["error_messages"]

    @pytest.mark.asyncio
    async def test_validate_object_with_errors(self, register_tools, mock_bridge):
        """validate_object should detect error states."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": False,
                    "object_name": "ErrorBox",
                    "shape_valid": True,
                    "has_errors": True,
                    "state": ["Invalid", "Touched"],
                    "recompute_needed": True,
                    "volume": 1000.0,
                    "area": 600.0,
                    "error_messages": [],
                    "warnings": [],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_object = register_tools["validate_object"]
        result = await validate_object("ErrorBox")

        assert result["valid"] is False
        assert result["has_errors"] is True
        assert "Invalid" in result["state"]
        assert result["recompute_needed"] is True

    @pytest.mark.asyncio
    async def test_validate_object_not_found(self, register_tools, mock_bridge):
        """validate_object should handle object not found."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": False,
                    "object_name": "NonExistent",
                    "shape_valid": False,
                    "has_errors": True,
                    "state": [],
                    "recompute_needed": False,
                    "volume": None,
                    "area": None,
                    "error_messages": [
                        "Object 'NonExistent' not found in document 'TestDoc'"
                    ],
                    "warnings": [],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_object = register_tools["validate_object"]
        result = await validate_object("NonExistent", doc_name="TestDoc")

        assert result["valid"] is False
        assert "not found" in result["error_messages"][0]

    @pytest.mark.asyncio
    async def test_validate_object_with_warnings(self, register_tools, mock_bridge):
        """validate_object should report warnings."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": True,
                    "object_name": "ThinBox",
                    "shape_valid": True,
                    "has_errors": False,
                    "state": [],
                    "recompute_needed": False,
                    "volume": 0.001,
                    "area": 1.0,
                    "error_messages": [],
                    "warnings": ["Shape has non-positive volume: 0.001"],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_object = register_tools["validate_object"]
        result = await validate_object("ThinBox")

        assert result["valid"] is True  # Valid but with warnings
        assert len(result["warnings"]) > 0

    # ========== validate_document tests ==========

    @pytest.mark.asyncio
    async def test_validate_document_healthy(self, register_tools, mock_bridge):
        """validate_document should return valid for healthy document."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": True,
                    "doc_name": "TestDoc",
                    "total_objects": 3,
                    "valid_objects": 3,
                    "invalid_objects": [],
                    "objects_with_errors": [],
                    "objects_needing_recompute": [],
                    "recompute_needed": False,
                    "summary": "Document 'TestDoc' is healthy: all 3 objects are valid",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_document = register_tools["validate_document"]
        result = await validate_document()

        assert result["valid"] is True
        assert result["total_objects"] == 3
        assert result["valid_objects"] == 3
        assert len(result["invalid_objects"]) == 0
        assert "healthy" in result["summary"]

    @pytest.mark.asyncio
    async def test_validate_document_with_invalid_objects(
        self, register_tools, mock_bridge
    ):
        """validate_document should detect invalid objects."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": False,
                    "doc_name": "TestDoc",
                    "total_objects": 5,
                    "valid_objects": 3,
                    "invalid_objects": ["BrokenBox", "BadCylinder"],
                    "objects_with_errors": ["BrokenBox"],
                    "objects_needing_recompute": ["BadCylinder"],
                    "recompute_needed": True,
                    "summary": "Document 'TestDoc' has issues: 2 invalid objects",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_document = register_tools["validate_document"]
        result = await validate_document("TestDoc")

        assert result["valid"] is False
        assert result["total_objects"] == 5
        assert result["valid_objects"] == 3
        assert "BrokenBox" in result["invalid_objects"]
        assert "BadCylinder" in result["invalid_objects"]
        assert result["recompute_needed"] is True

    @pytest.mark.asyncio
    async def test_validate_document_empty(self, register_tools, mock_bridge):
        """validate_document should handle empty document."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": True,
                    "doc_name": "EmptyDoc",
                    "total_objects": 0,
                    "valid_objects": 0,
                    "invalid_objects": [],
                    "objects_with_errors": [],
                    "objects_needing_recompute": [],
                    "recompute_needed": False,
                    "summary": "Document 'EmptyDoc' is healthy: all 0 objects are valid",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_document = register_tools["validate_document"]
        result = await validate_document("EmptyDoc")

        assert result["valid"] is True
        assert result["total_objects"] == 0

    @pytest.mark.asyncio
    async def test_validate_document_no_active(self, register_tools, mock_bridge):
        """validate_document should handle no active document."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "valid": False,
                    "doc_name": None,
                    "total_objects": 0,
                    "valid_objects": 0,
                    "invalid_objects": [],
                    "objects_with_errors": [],
                    "objects_needing_recompute": [],
                    "recompute_needed": False,
                    "summary": "No active document found",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        validate_document = register_tools["validate_document"]
        result = await validate_document()

        assert result["valid"] is False
        assert "No active document" in result["summary"]

    # ========== undo_if_invalid tests ==========

    @pytest.mark.asyncio
    async def test_undo_if_invalid_already_valid(self, register_tools, mock_bridge):
        """undo_if_invalid should not undo when document is already valid."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "was_valid": True,
                    "undone": False,
                    "invalid_objects": [],
                    "objects_with_errors": [],
                    "message": "Document is valid, no undo needed",
                    "validation_after": None,
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        undo_if_invalid = register_tools["undo_if_invalid"]
        result = await undo_if_invalid()

        assert result["was_valid"] is True
        assert result["undone"] is False
        assert "no undo needed" in result["message"]

    @pytest.mark.asyncio
    async def test_undo_if_invalid_performs_undo(self, register_tools, mock_bridge):
        """undo_if_invalid should undo when invalid objects exist."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "was_valid": False,
                    "undone": True,
                    "invalid_objects": ["BrokenBox"],
                    "objects_with_errors": [],
                    "message": "Undid last operation. Document is now valid.",
                    "validation_after": {
                        "valid": True,
                        "invalid_objects": [],
                        "objects_with_errors": [],
                    },
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        undo_if_invalid = register_tools["undo_if_invalid"]
        result = await undo_if_invalid()

        assert result["was_valid"] is False
        assert result["undone"] is True
        assert "BrokenBox" in result["invalid_objects"]
        assert result["validation_after"]["valid"] is True

    @pytest.mark.asyncio
    async def test_undo_if_invalid_still_invalid_after_undo(
        self, register_tools, mock_bridge
    ):
        """undo_if_invalid should report when still invalid after undo."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "was_valid": False,
                    "undone": True,
                    "invalid_objects": ["BrokenBox", "BrokenCylinder"],
                    "objects_with_errors": [],
                    "message": "Undid last operation, but document still has issues.",
                    "validation_after": {
                        "valid": False,
                        "invalid_objects": ["BrokenBox"],
                        "objects_with_errors": [],
                    },
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        undo_if_invalid = register_tools["undo_if_invalid"]
        result = await undo_if_invalid()

        assert result["undone"] is True
        assert result["validation_after"]["valid"] is False
        assert "still has issues" in result["message"]

    @pytest.mark.asyncio
    async def test_undo_if_invalid_with_doc_name(self, register_tools, mock_bridge):
        """undo_if_invalid should accept doc_name parameter."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "was_valid": True,
                    "undone": False,
                    "invalid_objects": [],
                    "objects_with_errors": [],
                    "message": "Document is valid, no undo needed",
                    "validation_after": None,
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        undo_if_invalid = register_tools["undo_if_invalid"]
        result = await undo_if_invalid(doc_name="SpecificDoc")

        assert result["was_valid"] is True
        # Verify the doc_name was passed in the code
        call_args = mock_bridge.execute_python.call_args[0][0]
        assert "SpecificDoc" in call_args

    # ========== check_printability tests ==========

    @pytest.mark.asyncio
    async def test_check_printability_valid(self, register_tools, mock_bridge):
        """check_printability should report a printable solid as valid."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "is_valid": True,
                    "is_watertight": True,
                    "solids": 1,
                    "shells": 1,
                    "volume": 1000.0,
                    "bounding_box": {
                        "x_min": 0.0,
                        "y_min": 0.0,
                        "z_min": 0.0,
                        "x_max": 10.0,
                        "y_max": 10.0,
                        "z_max": 10.0,
                        "x_length": 10.0,
                        "y_length": 10.0,
                        "z_length": 10.0,
                        "diagonal": 17.3205,
                    },
                    "mesh_stats": {
                        "triangles": 12,
                        "edges": 18,
                        "components": 1,
                        "non_manifold": False,
                        "self_intersections": False,
                        "is_solid": True,
                    },
                    "wall_thickness_estimate": 10.0,
                    "min_wall_thickness": 1.0,
                    "warnings": [],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        check_printability = register_tools["check_printability"]
        result = await check_printability("Box")

        assert result["is_valid"] is True
        assert result["is_watertight"] is True
        assert result["mesh_stats"]["is_solid"] is True
        assert result["wall_thickness_estimate"] == 10.0
        assert result["warnings"] == []
        mock_bridge.execute_python.assert_called_once()

    @pytest.mark.asyncio
    async def test_check_printability_thin_walls(self, register_tools, mock_bridge):
        """check_printability should warn about thin walls."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "is_valid": True,
                    "is_watertight": True,
                    "solids": 1,
                    "shells": 1,
                    "volume": 10.0,
                    "bounding_box": {
                        "x_min": 0.0,
                        "y_min": 0.0,
                        "z_min": 0.0,
                        "x_max": 10.0,
                        "y_max": 10.0,
                        "z_max": 0.5,
                        "x_length": 10.0,
                        "y_length": 10.0,
                        "z_length": 0.5,
                        "diagonal": 14.1767,
                    },
                    "mesh_stats": {
                        "triangles": 12,
                        "edges": 18,
                        "components": 1,
                        "non_manifold": False,
                        "self_intersections": False,
                        "is_solid": True,
                    },
                    "wall_thickness_estimate": 0.5,
                    "min_wall_thickness": 1.0,
                    "warnings": [
                        "Minimum dimension/wall thickness estimate (0.5 mm) is below threshold of 1.0 mm"
                    ],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        check_printability = register_tools["check_printability"]
        result = await check_printability("ThinBox", min_wall_thickness=1.0)

        assert result["is_valid"] is True  # Valid but with warnings
        assert len(result["warnings"]) > 0
        assert "below threshold" in result["warnings"][0]

    @pytest.mark.asyncio
    async def test_check_printability_not_watertight(self, register_tools, mock_bridge):
        """check_printability should detect non-solid mesh."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "is_valid": False,
                    "is_watertight": False,
                    "solids": 0,
                    "shells": 1,
                    "volume": 0.0,
                    "bounding_box": None,
                    "mesh_stats": {
                        "triangles": 10,
                        "edges": 15,
                        "components": 1,
                        "non_manifold": True,
                        "self_intersections": False,
                        "is_solid": False,
                    },
                    "wall_thickness_estimate": 1.0,
                    "min_wall_thickness": 1.0,
                    "warnings": [
                        "Mesh is not solid (has holes or open boundaries)",
                        "Mesh has non-manifold geometry",
                    ],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        check_printability = register_tools["check_printability"]
        result = await check_printability("OpenShell")

        assert result["is_valid"] is False
        assert result["is_watertight"] is False
        assert result["mesh_stats"]["is_solid"] is False

    @pytest.mark.asyncio
    async def test_check_printability_not_found(self, register_tools, mock_bridge):
        """check_printability should handle missing object."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "is_valid": False,
                    "is_watertight": False,
                    "solids": 0,
                    "shells": 0,
                    "volume": None,
                    "bounding_box": None,
                    "mesh_stats": None,
                    "wall_thickness_estimate": None,
                    "min_wall_thickness": 1.0,
                    "warnings": ["Object 'Missing' not found in document 'TestDoc'"],
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        check_printability = register_tools["check_printability"]
        result = await check_printability("Missing", doc_name="TestDoc")

        assert result["is_valid"] is False
        assert "not found" in result["warnings"][0]

    @pytest.mark.asyncio
    async def test_check_printability_sends_printer_and_density(
        self, register_tools, mock_bridge
    ):
        """The payload gets the build volume and the density of the material."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=False,
                result=None,
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback="boom",
            )
        )
        check = register_tools["check_printability"]
        result = await check("Box", printer_volume=[220, 220, 250], material="PETG")
        assert result["warnings"] == ["boom"]
        code = mock_bridge.execute_python.call_args.args[0]
        assert "[220, 220, 250]" in code
        assert "1270" in code
        with pytest.raises(ValueError, match="three positive sizes"):
            await check("Box", printer_volume=[220, 0, 250])

    # ========== safe_execute tests ==========

    @pytest.mark.asyncio
    async def test_safe_execute_success(self, register_tools, mock_bridge):
        """safe_execute should succeed with valid code."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "success": True,
                    "result": {"created": "Box"},
                    "rolled_back": False,
                    "execution_success": True,
                    "execution_error": None,
                    "validation": {
                        "valid": True,
                        "invalid_objects": [],
                        "objects_with_errors": [],
                    },
                    "message": "Operation completed successfully",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        safe_execute = register_tools["safe_execute"]
        result = await safe_execute('_result_ = {"created": "Box"}')

        assert result["success"] is True
        assert result["result"]["created"] == "Box"
        assert result["rolled_back"] is False
        assert result["execution_success"] is True
        assert result["validation"]["valid"] is True

    @pytest.mark.asyncio
    async def test_safe_execute_execution_failure(self, register_tools, mock_bridge):
        """safe_execute should rollback on execution failure."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "success": False,
                    "result": None,
                    "rolled_back": True,
                    "execution_success": False,
                    "execution_error": "NameError: name 'undefined' is not defined",
                    "validation": None,
                    "message": "Execution failed: NameError (rolled back)",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        safe_execute = register_tools["safe_execute"]
        result = await safe_execute("undefined_function()")

        assert result["success"] is False
        assert result["rolled_back"] is True
        assert result["execution_success"] is False
        assert "NameError" in result["execution_error"]

    @pytest.mark.asyncio
    async def test_safe_execute_validation_failure(self, register_tools, mock_bridge):
        """safe_execute should rollback on validation failure."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "success": False,
                    "result": None,
                    "rolled_back": True,
                    "execution_success": True,
                    "execution_error": None,
                    "validation": {
                        "valid": False,
                        "invalid_objects": ["BrokenBox"],
                        "objects_with_errors": [],
                    },
                    "message": "Validation failed: 1 invalid objects (rolled back)",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        safe_execute = register_tools["safe_execute"]
        result = await safe_execute("create_broken_box()")

        assert result["success"] is False
        assert result["rolled_back"] is True
        assert result["execution_success"] is True
        assert result["validation"]["valid"] is False

    @pytest.mark.asyncio
    async def test_safe_execute_no_auto_undo(self, register_tools, mock_bridge):
        """safe_execute should not rollback when auto_undo_on_failure is False."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "success": False,
                    "result": None,
                    "rolled_back": False,
                    "execution_success": True,
                    "execution_error": None,
                    "validation": {
                        "valid": False,
                        "invalid_objects": ["BrokenBox"],
                        "objects_with_errors": [],
                    },
                    "message": "Validation failed: 1 invalid objects",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        safe_execute = register_tools["safe_execute"]
        result = await safe_execute("create_broken_box()", auto_undo_on_failure=False)

        assert result["success"] is False
        assert result["rolled_back"] is False

    @pytest.mark.asyncio
    async def test_safe_execute_no_validation(self, register_tools, mock_bridge):
        """safe_execute should skip validation when validate_after is False."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "success": True,
                    "result": {"done": True},
                    "rolled_back": False,
                    "execution_success": True,
                    "execution_error": None,
                    "validation": None,
                    "message": "Operation completed successfully",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        safe_execute = register_tools["safe_execute"]
        result = await safe_execute('_result_ = {"done": True}', validate_after=False)

        assert result["success"] is True
        assert result["validation"] is None

    @pytest.mark.asyncio
    async def test_safe_execute_with_doc_name(self, register_tools, mock_bridge):
        """safe_execute should accept doc_name parameter."""
        mock_bridge.execute_python = AsyncMock(
            return_value=ExecutionResult(
                success=True,
                result={
                    "success": True,
                    "result": None,
                    "rolled_back": False,
                    "execution_success": True,
                    "execution_error": None,
                    "validation": {
                        "valid": True,
                        "invalid_objects": [],
                        "objects_with_errors": [],
                    },
                    "message": "Operation completed successfully",
                },
                stdout="",
                stderr="",
                execution_time_ms=1.0,
                error_traceback=None,
            )
        )

        safe_execute = register_tools["safe_execute"]
        result = await safe_execute("pass", doc_name="MyDocument")

        assert result["success"] is True
        # Verify doc_name was passed
        call_args = mock_bridge.execute_python.call_args[0][0]
        assert "MyDocument" in call_args


class TestValidationToolsRegistration:
    """Tests for validation tools registration."""

    def test_all_tools_registered(self):
        """Verify all validation tools are registered."""
        from unittest.mock import MagicMock

        from freecad_mcp.tools.validation import register_validation_tools

        mcp = MagicMock()
        registered_tools = {}

        def tool_decorator():
            def wrapper(func):
                registered_tools[func.__name__] = func
                return func

            return wrapper

        mcp.tool = tool_decorator

        async def get_bridge():
            return MagicMock()

        register_validation_tools(
            mcp,
            get_bridge,
            enable_unsafe_tools=True,
        )

        expected_tools = [
            "validate_object",
            "validate_document",
            "undo_if_invalid",
            "check_printability",
            "safe_execute",
        ]

        for tool_name in expected_tools:
            assert tool_name in registered_tools, f"Tool {tool_name} not registered"

        assert len(registered_tools) == len(expected_tools)
        assert "check_printability" in registered_tools
        assert "safe_execute" in registered_tools
        assert "execute_python" not in registered_tools
