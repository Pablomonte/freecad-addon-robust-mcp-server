"""Tests that prompts respect the safe/unsafe tool profile."""

from unittest.mock import MagicMock

import pytest

from freecad_mcp.prompts.freecad import register_prompts


class TestPromptGating:
    """Verify prompts do not reference tools hidden in safe mode."""

    @pytest.fixture
    def mock_mcp(self):
        """Create a mock MCP server that captures prompt registrations."""
        mcp = MagicMock()
        mcp._registered_prompts = {}

        def prompt_decorator():
            def wrapper(func):
                mcp._registered_prompts[func.__name__] = func
                return func

            return wrapper

        mcp.prompt = prompt_decorator
        return mcp

    @pytest.fixture
    def register_prompts_fixture(self, mock_mcp):
        """Return a helper that registers prompts with a given flag."""

        def _register(enable_unsafe_tools: bool):
            async def get_bridge():
                return None

            register_prompts(
                mock_mcp, get_bridge, enable_unsafe_tools=enable_unsafe_tools
            )
            return mock_mcp._registered_prompts

        return _register

    @pytest.mark.asyncio
    async def test_safe_profile_hides_macro_prompt_and_unsafe_tool_names(
        self, register_prompts_fixture
    ):
        """Safe mode must not register macro_development or mention unsafe tools."""
        prompts = register_prompts_fixture(False)

        assert "macro_development" not in prompts

        unsafe_tool_names = [
            "execute_python",
            "safe_execute",
            "create_macro",
            "create_macro_from_template",
            "run_macro",
        ]
        for name, func in prompts.items():
            # Provide required arguments where needed.
            if name == "freecad_guidance":
                text = await func(task_type="general")
            elif name == "design_part":
                text = await func(description="test part")
            elif name == "create_sketch_guide":
                text = await func(shape_type="rectangle")
            elif name == "export_guide":
                text = await func(target_format="STEP")
            elif name == "import_guide":
                text = await func(source_format="STEP")
            else:
                text = await func()
            for tool_name in unsafe_tool_names:
                assert tool_name not in text, (
                    f"{name} references hidden tool {tool_name}"
                )

    @pytest.mark.asyncio
    async def test_unsafe_profile_keeps_macro_prompt(self, register_prompts_fixture):
        """Unsafe mode must register the macro_development prompt."""
        prompts = register_prompts_fixture(True)
        assert "macro_development" in prompts
        assert "create_macro" in await prompts["macro_development"]()

    @pytest.mark.asyncio
    async def test_safe_profile_still_returns_other_prompts(
        self, register_prompts_fixture
    ):
        """Safe mode should still register all non-macro prompts."""
        prompts = register_prompts_fixture(False)
        assert "freecad_startup" in prompts
        assert "freecad_guidance" in prompts
        assert "export_guide" in prompts
        assert "troubleshooting" in prompts
