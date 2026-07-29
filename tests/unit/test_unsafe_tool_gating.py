"""Security regression tests for arbitrary-code tool registration."""

from unittest.mock import MagicMock

from freecad_mcp.tools.execution import register_execution_tools
from freecad_mcp.tools.validation import register_validation_tools


def capture_mcp_tools() -> tuple[MagicMock, dict[str, object]]:
    """Create a minimal MCP double that records decorated tools."""
    mcp = MagicMock()
    registered: dict[str, object] = {}

    def tool_decorator():
        def wrapper(func):
            registered[func.__name__] = func
            return func

        return wrapper

    mcp.tool = tool_decorator
    return mcp, registered


async def get_bridge() -> MagicMock:
    """Return an unused bridge double."""
    return MagicMock()


def test_arbitrary_code_tools_are_hidden_by_default() -> None:
    """The default tool list must not expose either arbitrary-code surface."""
    execution_mcp, execution_tools = capture_mcp_tools()
    validation_mcp, validation_tools = capture_mcp_tools()

    register_execution_tools(execution_mcp, get_bridge)
    register_validation_tools(validation_mcp, get_bridge)

    assert "execute_python" not in execution_tools
    assert "safe_execute" not in validation_tools
    assert "get_freecad_version" in execution_tools
    assert "validate_document" in validation_tools


def test_default_server_does_not_publish_unsafe_or_macro_tools() -> None:
    """The actual default MCP server tool list must be safe."""
    from freecad_mcp.server import mcp

    registered = set(mcp._tool_manager._tools)

    assert "execute_python" not in registered
    assert "safe_execute" not in registered
    assert "run_macro" not in registered
    assert "create_macro" not in registered
    assert "get_freecad_version" in registered
    assert "validate_document" in registered


def test_arbitrary_code_tools_require_explicit_opt_in() -> None:
    """Both arbitrary-code tools should appear after the explicit opt-in."""
    execution_mcp, execution_tools = capture_mcp_tools()
    validation_mcp, validation_tools = capture_mcp_tools()

    register_execution_tools(
        execution_mcp,
        get_bridge,
        enable_unsafe_tools=True,
    )
    register_validation_tools(
        validation_mcp,
        get_bridge,
        enable_unsafe_tools=True,
    )

    assert "execute_python" in execution_tools
    assert "safe_execute" in validation_tools
