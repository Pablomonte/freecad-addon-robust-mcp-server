"""Bridge authentication utilities for the FreeCAD Robust MCP Bridge.

SPDX-License-Identifier: MIT
Copyright (c) 2025 Sean P. Kane (GitHub: spkane)
"""

from __future__ import annotations

import contextlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Any

TOKEN_ENV_VAR = "FREECAD_BRIDGE_TOKEN"  # noqa: S105  # nosec B105
TOKEN_FILE_ENV_VAR = "FREECAD_BRIDGE_TOKEN_FILE"  # noqa: S105  # nosec B105
DEFAULT_TOKEN_PATH = Path.home() / ".config" / "freecad-mcp" / "bridge-token"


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


def ensure_bridge_token() -> str:
    """Return an existing token or generate and persist a new one.

    The token is read from ``FREECAD_BRIDGE_TOKEN`` if set. Otherwise, an
    existing token file is reused. If no token exists, a 256-bit random token
    is generated and written to the token file with mode ``0o600``.

    Returns:
        The bridge token string.
    """
    token = load_bridge_token()
    if token:
        return token

    token = secrets.token_hex(32)
    token_path = get_token_path()
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(token)
    with contextlib.suppress(OSError):
        # Best-effort: restrict token file to owner on POSIX platforms
        token_path.chmod(0o600)
    return token


def verify_bridge_token(token: Any, expected: str | None) -> bool:
    """Constant-time comparison of the supplied token against the expected token.

    Args:
        token: The token supplied by the client.
        expected: The expected token. If None, the check fails.

    Returns:
        True if the token matches, False otherwise.
    """
    if expected is None or token is None:
        return False
    return hmac.compare_digest(str(token), str(expected))
