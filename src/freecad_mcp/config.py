"""Configuration management for FreeCAD Robust MCP Server.

This module handles all configuration settings for the Robust MCP Server,
including FreeCAD connection settings, execution limits, and logging.
"""

from enum import Enum
from pathlib import Path
from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class FreecadMode(str, Enum):
    """FreeCAD connection mode."""

    EMBEDDED = "embedded"
    SOCKET = "socket"
    XMLRPC = "xmlrpc"


class TransportType(str, Enum):
    """MCP transport type."""

    STDIO = "stdio"
    HTTP = "http"


class ServerConfig(BaseSettings):
    """Configuration for the FreeCAD Robust MCP Server.

    Settings are loaded from environment variables with the FREECAD_ prefix.
    For example, FREECAD_MODE sets the mode field.

    Attributes:
        mode: Connection mode - 'embedded', 'socket', or 'xmlrpc'.
        freecad_path: Path to FreeCAD's lib directory (for embedded mode).
        socket_host: Hostname for socket/xmlrpc connection.
        socket_port: Port for JSON-RPC socket connection (default 9876).
        xmlrpc_port: Port for XML-RPC connection (default 9875, neka-nat compatible).
        timeout_ms: Default execution timeout in milliseconds.
        max_output_size: Maximum output size in bytes.
        gmsh_path: Path to Gmsh, for structural analysis.
        ccx_path: Path to CalculiX, for structural analysis.
        transport: MCP transport type.
        http_host: Bind address for HTTP transport.
        http_port: Port for HTTP transport.
        log_level: Logging level.
    """

    model_config = SettingsConfigDict(
        env_prefix="FREECAD_",
        env_file=".env",
        env_file_encoding="utf-8",
        # The .env of the working folder also has variables of other programs
        extra="ignore",
        case_sensitive=False,
    )

    # FreeCAD connection settings
    mode: FreecadMode = FreecadMode.XMLRPC
    freecad_path: Annotated[
        Path | None,
        Field(
            description="Path to FreeCAD's lib directory",
            alias="FREECAD_PATH",
        ),
    ] = None

    # Socket settings (for socket mode)
    socket_host: Annotated[
        str,
        Field(description="Socket/XML-RPC server hostname"),
    ] = "localhost"
    socket_port: Annotated[
        int,
        Field(ge=1, le=65535, description="Socket server port (JSON-RPC)"),
    ] = 9876
    xmlrpc_port: Annotated[
        int,
        Field(ge=1, le=65535, description="XML-RPC server port (neka-nat compatible)"),
    ] = 9875

    # Execution limits
    timeout_ms: Annotated[
        int,
        Field(ge=1000, le=600000, description="Execution timeout in ms"),
    ] = 30000
    max_output_size: Annotated[
        int,
        Field(ge=1000, description="Maximum output size in bytes"),
    ] = 1_000_000

    # Programs for structural analysis. Searched in PATH if None.
    gmsh_path: Annotated[
        Path | None,
        Field(description="Path to the Gmsh executable"),
    ] = None
    ccx_path: Annotated[
        Path | None,
        Field(description="Path to the CalculiX (ccx) executable"),
    ] = None

    # Workspace sandboxing. If set, open/import/save/export paths must resolve
    # to a location inside this directory. Symlinks are resolved before the
    # check, so a symlink that escapes the workspace is rejected.
    workspace_root: Annotated[
        Path | None,
        Field(
            description="Directory that file-based tools are restricted to. None disables restriction.",
        ),
    ] = None

    # MCP transport settings
    transport: TransportType = TransportType.STDIO
    http_host: Annotated[
        str,
        Field(description="HTTP bind address"),
    ] = "127.0.0.1"
    http_port: Annotated[
        int,
        Field(ge=1, le=65535, description="HTTP server port"),
    ] = 8000

    # Logging
    log_level: str = "INFO"

    # Security settings. This is not a sandbox: when enabled, unsafe tools run
    # with the same host permissions as FreeCAD.
    enable_unsafe_tools: Annotated[
        bool,
        Field(
            description=(
                "Expose arbitrary Python execution and macro tools. "
                "Disabled by default because this grants host code execution."
            )
        ),
    ] = False


def get_config() -> ServerConfig:
    """Get the server configuration.

    Returns:
        ServerConfig instance populated from environment variables.
    """
    return ServerConfig()
