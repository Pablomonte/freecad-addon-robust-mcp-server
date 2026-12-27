"""Client-side authentication utilities for the FreeCAD MCP bridge.

These helpers locate the shared bridge token used to authenticate requests to
a running FreeCAD Robust MCP Bridge server.
"""

from __future__ import annotations

import os
from pathlib import Path

TOKEN_ENV_VAR = "FREECAD_BRIDGE_TOKEN"  # noqa: S105  # nosec B105
TOKEN_FILE_ENV_VAR = "FREECAD_BRIDGE_TOKEN_FILE"  # noqa: S105  # nosec B105
DEFAULT_TOKEN_PATH = Path.home() / ".config" / "freecad-mcp" / "bridge-token"


class BridgeAuthenticationError(ConnectionError):
    """Raised when a bridge token is required but cannot be located."""


def get_token_path() -> Path:
    """Return the configured bridge token file path.

    Returns:
        Path to the token file. The path can be overridden with the
        ``FREECAD_BRIDGE_TOKEN_FILE`` environment variable.
    """
    token_file = os.environ.get(TOKEN_FILE_ENV_VAR)
    if token_file:
        return Path(token_file)
    return DEFAULT_TOKEN_PATH


def load_bridge_token() -> str | None:
    """Load the bridge token from environment or file.

    Returns:
        The bridge token if available, otherwise None.
    """
    token = os.environ.get(TOKEN_ENV_VAR)
    if token:
        return token

    token_path = get_token_path()
    if token_path.exists():
        return token_path.read_text().strip()

    return None


def require_bridge_token() -> str:
    """Return the bridge token, raising if it cannot be found.

    Raises:
        BridgeAuthenticationError: If no token is available.

    Returns:
        The bridge token string.
    """
    token = load_bridge_token()
    if token:
        return token
    token_path = get_token_path()
    raise BridgeAuthenticationError(
        f"No bridge token found. Set {TOKEN_ENV_VAR} or ensure "
        f"the token file exists at {token_path}. The FreeCAD Robust MCP Bridge "
        "generates this token automatically when it starts."
    )
