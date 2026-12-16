"""Tests for bridge authentication helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from freecad_mcp.bridge.auth import (
    BridgeAuthenticationError,
    load_bridge_token,
    require_bridge_token,
)
from freecad_mcp.bridge.xmlrpc import AuthenticatedXmlRpcProxy


class TestLoadBridgeToken:
    """Tests for load_bridge_token."""

    def test_loads_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Token should be read from FREECAD_BRIDGE_TOKEN env var."""
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN", "env-token")
        monkeypatch.delenv("FREECAD_BRIDGE_TOKEN_FILE", raising=False)
        assert load_bridge_token() == "env-token"

    def test_loads_from_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Token should be read from configured token file."""
        token_path = tmp_path / "bridge-token"
        token_path.write_text("file-token\n")
        monkeypatch.delenv("FREECAD_BRIDGE_TOKEN", raising=False)
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN_FILE", str(token_path))
        assert load_bridge_token() == "file-token"

    def test_env_precedence_over_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Environment variable should take precedence over token file."""
        token_path = tmp_path / "bridge-token"
        token_path.write_text("file-token\n")
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN", "env-token")
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN_FILE", str(token_path))
        assert load_bridge_token() == "env-token"

    def test_returns_none_when_missing(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Should return None when no token is available."""
        monkeypatch.delenv("FREECAD_BRIDGE_TOKEN", raising=False)
        # Not the default path: a machine that runs the bridge has a token there
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN_FILE", str(tmp_path / "missing"))
        assert load_bridge_token() is None


class TestRequireBridgeToken:
    """Tests for require_bridge_token."""

    def test_returns_token_when_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Should return the token when available."""
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN", "env-token")
        assert require_bridge_token() == "env-token"

    def test_raises_when_missing(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Should raise BridgeAuthenticationError when no token exists."""
        monkeypatch.delenv("FREECAD_BRIDGE_TOKEN", raising=False)
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN_FILE", str(tmp_path / "missing"))
        with pytest.raises(BridgeAuthenticationError):
            require_bridge_token()


TEST_TOKEN = "test-token"  # noqa: S105


class TestAuthenticatedXmlRpcProxy:
    """Tests for AuthenticatedXmlRpcProxy token injection."""

    @pytest.fixture
    def mock_proxy(self):
        """Create a mock XML-RPC proxy."""
        mock_server_proxy = mock.MagicMock()
        mock_server_proxy.execute = mock.MagicMock(return_value={"success": True})
        mock_server_proxy.get_view = mock.MagicMock(
            return_value={"success": True, "data": "abc"}
        )
        mock_server_proxy.ping = mock.MagicMock(return_value={"pong": True})
        mock_server_proxy.get_instance_id = mock.MagicMock(
            return_value={"instance_id": "abc123"}
        )

        with mock.patch("xmlrpc.client.ServerProxy", return_value=mock_server_proxy):
            yield mock_server_proxy

    def test_execute_injects_token(self, mock_proxy) -> None:
        """execute should receive the token as a second argument."""
        proxy = AuthenticatedXmlRpcProxy("http://localhost:9875", token=TEST_TOKEN)
        result = proxy.execute("_result_ = 1 + 1")

        mock_proxy.execute.assert_called_once_with("_result_ = 1 + 1", TEST_TOKEN)
        assert result == {"success": True}

    def test_execute_passes_through_existing_token(self, mock_proxy) -> None:
        """execute should not double-inject when token is already provided."""
        proxy = AuthenticatedXmlRpcProxy("http://localhost:9875", token=TEST_TOKEN)
        proxy.execute("_result_ = 1 + 1", "user-token")

        mock_proxy.execute.assert_called_once_with("_result_ = 1 + 1", "user-token")

    def test_get_view_injects_token(self, mock_proxy) -> None:
        """get_view should receive the token as a fourth argument."""
        proxy = AuthenticatedXmlRpcProxy("http://localhost:9875", token=TEST_TOKEN)
        proxy.get_view(800, 600, "Isometric")

        mock_proxy.get_view.assert_called_once_with(800, 600, "Isometric", TEST_TOKEN)

    def test_ping_does_not_inject_token(self, mock_proxy) -> None:
        """ping should be passed through without a token."""
        proxy = AuthenticatedXmlRpcProxy("http://localhost:9875", token=TEST_TOKEN)
        proxy.ping()

        mock_proxy.ping.assert_called_once_with()

    def test_get_instance_id_does_not_inject_token(self, mock_proxy) -> None:
        """get_instance_id should be passed through without a token."""
        proxy = AuthenticatedXmlRpcProxy("http://localhost:9875", token=TEST_TOKEN)
        proxy.get_instance_id()

        mock_proxy.get_instance_id.assert_called_once_with()

    def test_loads_token_when_none_provided(
        self, mock_proxy, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Should load the token from environment when none is provided."""
        monkeypatch.setenv("FREECAD_BRIDGE_TOKEN", "loaded-token")
        proxy = AuthenticatedXmlRpcProxy("http://localhost:9875")
        proxy.execute("code")

        mock_proxy.execute.assert_called_once_with("code", "loaded-token")


def _import_server_auth() -> Any:
    """Import the server auth module without importing the FreeCAD workbench package."""
    import importlib.util

    auth_path = (
        Path(__file__).resolve().parents[2]
        / "freecad"
        / "RobustMCPBridge"
        / "freecad_mcp_bridge"
        / "auth.py"
    )
    spec = importlib.util.spec_from_file_location("server_auth_module", auth_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestServerAuthHelpers:
    """Tests for the server-side auth utilities."""

    def test_verify_bridge_token_constant_time(self) -> None:
        """verify_bridge_token should reject missing or invalid tokens."""
        server_auth = _import_server_auth()

        assert server_auth.verify_bridge_token("abc", "abc") is True
        assert server_auth.verify_bridge_token("abc", "def") is False
        assert server_auth.verify_bridge_token(None, "abc") is False
        assert server_auth.verify_bridge_token("abc", None) is False

    def test_ensure_bridge_token_generates_and_loads(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """ensure_bridge_token should generate a token and persist it."""
        server_auth = _import_server_auth()

        token_path = tmp_path / "bridge-token"
        monkeypatch.delenv(server_auth.TOKEN_ENV_VAR, raising=False)
        monkeypatch.setenv(server_auth.TOKEN_FILE_ENV_VAR, str(token_path))

        token1 = server_auth.ensure_bridge_token()
        token2 = server_auth.ensure_bridge_token()

        assert token1 == token2
        assert len(token1) >= 32
        assert token_path.exists()
        # The generated token is the file content
        assert token_path.read_text().strip() == token1

    def test_ensure_bridge_token_uses_env_var(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """ensure_bridge_token should use the env var when set."""
        server_auth = _import_server_auth()

        token_path = tmp_path / "bridge-token"
        monkeypatch.setenv(server_auth.TOKEN_ENV_VAR, "env-token")
        monkeypatch.setenv(server_auth.TOKEN_FILE_ENV_VAR, str(token_path))

        token = server_auth.ensure_bridge_token()
        expected = "env-token"
        assert token == expected
        # Token file should not be created when env var is used
        assert not token_path.exists()
