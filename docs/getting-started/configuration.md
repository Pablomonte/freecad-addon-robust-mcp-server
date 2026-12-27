# Configuration

Configure the FreeCAD Robust MCP Server using environment variables and MCP client settings.

---

## Environment Variables

| Variable                      | Description                                                        | Default                              |
| ----------------------------- | ------------------------------------------------------------------ | ------------------------------------ |
| `FREECAD_MODE`                | Connection mode: `xmlrpc`, `socket`, or `embedded`                 | `xmlrpc`                             |
| `FREECAD_PATH`                | Path to FreeCAD's lib directory (embedded mode only)               | Auto-detect                          |
| `FREECAD_SOCKET_HOST`         | Socket/XML-RPC server hostname                                     | `localhost`                          |
| `FREECAD_SOCKET_PORT`         | JSON-RPC socket server port                                        | `9876`                               |
| `FREECAD_XMLRPC_PORT`         | XML-RPC server port                                                | `9875`                               |
| `FREECAD_HTTP_HOST`           | HTTP transport bind address                                        | `127.0.0.1`                          |
| `FREECAD_HTTP_PORT`           | HTTP transport port                                                | `8000`                               |
| `FREECAD_TIMEOUT_MS`          | Execution timeout in ms                                            | `30000`                              |
| `FREECAD_BINARY`              | FreeCAD executable for `freecad-bridge launch` (an AppImage works) | `freecad` in the PATH                |
| `FREECAD_BRIDGE_STARTUP`      | Path of `startup_bridge.py` for `freecad-bridge launch`            | found automatically                  |
| `FREECAD_ENABLE_UNSAFE_TOOLS` | Expose arbitrary Python and macro tools                            | `false`                              |
| `FREECAD_BRIDGE_TOKEN`        | Shared secret token for the FreeCAD bridge session                 | Generated automatically              |
| `FREECAD_BRIDGE_TOKEN_FILE`   | File path containing the bridge token                              | `~/.config/freecad-mcp/bridge-token` |
| `FREECAD_MCP_TESTING`         | Print instance IDs to stderr for test automation                   | `false`                              |

<!-- markdownlint-disable MD046 -- the code belongs to the admonition -->

!!! warning "Unsafe tools are disabled by default"
    `execute_python`, `safe_execute`, and the six macro tools can execute or
    persist arbitrary code on the FreeCAD host. They are not sandboxed. Enable
    them only for trusted clients in an isolated environment:

    ```bash
    export FREECAD_ENABLE_UNSAFE_TOOLS=true
    ```

    Loopback-only transport reduces network exposure but does not authenticate
    other processes running as the same user.

    Do not set `FREECAD_HTTP_HOST=0.0.0.0` without an authenticated reverse
    proxy or equivalent trusted network boundary.

<!-- markdownlint-enable MD046 -->

---

## Bridge Authentication Token

When the FreeCAD Robust MCP Bridge starts, it generates a random per-session
token and writes it to `~/.config/freecad-mcp/bridge-token` (mode `0o600`). The
MCP server reads this file automatically so you normally do not need to configure
anything manually.

Override the token for testing or container setups:

```bash
export FREECAD_BRIDGE_TOKEN="my-fixed-token-for-ci"
# Optional: write it to a different file
export FREECAD_BRIDGE_TOKEN_FILE="/run/secrets/freecad-bridge-token"
```

Both the bridge and the client must share the same token. Calls to privileged
bridge endpoints (`execute` and `get_view`) are rejected without it. `ping` and
`get_instance_id` remain open for health checks.

---

## Connection Modes

The Robust MCP Server supports three connection modes:

| Mode       | Description                                 | Platform Support                          |
| ---------- | ------------------------------------------- | ----------------------------------------- |
| `xmlrpc`   | Connects to FreeCAD via XML-RPC (port 9875) | **All platforms** (recommended)           |
| `socket`   | Connects via JSON-RPC socket (port 9876)    | **All platforms**                         |
| `embedded` | Imports FreeCAD directly into process       | **Linux only** (crashes on macOS/Windows) |

### XML-RPC Mode (Recommended)

The default and recommended mode. Works on all platforms.

```bash
export FREECAD_MODE=xmlrpc
freecad-mcp
```

### Socket Mode

Alternative to XML-RPC using JSON-RPC over TCP sockets.

```bash
export FREECAD_MODE=socket
freecad-mcp
```

### Embedded Mode (Linux Only)

!!! warning "Linux Only"
Embedded mode only works on Linux. On macOS and Windows, it will crash because FreeCAD's `FreeCAD.so` library links to its bundled Python, which conflicts with external Python interpreters.

Embedded mode imports FreeCAD directly into the Robust MCP Server process for fastest execution.

```bash
export FREECAD_MODE=embedded
export FREECAD_PATH=/usr/lib/freecad/lib
freecad-mcp
```

**Note:** Embedded mode testing is minimal. For production use, prefer `xmlrpc` or `socket` modes.

---

## MCP Client Configuration

### Claude Code / Claude Desktop

Add to `~/.claude/claude_desktop_config.json` or a project `.mcp.json` file:

```json
{
  "mcpServers": {
    "freecad": {
      "command": "freecad-mcp",
      "env": {
        "FREECAD_MODE": "xmlrpc"
      }
    }
  }
}
```

If installed from source with mise/uv:

```json
{
  "mcpServers": {
    "freecad": {
      "command": "/path/to/mise/shims/uv",
      "args": ["run", "--project", "/path/to/freecad-robust-mcp-and-more", "freecad-mcp"],
      "env": {
        "FREECAD_MODE": "xmlrpc"
      }
    }
  }
}
```

### Docker Configuration

```json
{
  "mcpServers": {
    "freecad": {
      "command": "docker",
      "args": [
        "run", "--rm", "-i",
        "-e", "FREECAD_MODE=xmlrpc",
        "-e", "FREECAD_SOCKET_HOST=host.docker.internal",
        "spkane/freecad-robust-mcp"
      ]
    }
  }
}
```

---

## AI Guidance Auto-Loading (Recommended)

The FreeCAD MCP server provides built-in guidance resources and prompts to help AI assistants
work effectively with FreeCAD. For the best experience, configure your AI client to automatically
load this guidance when connecting.

### Available Guidance

| Name                       | Type     | Description                                                                 |
| -------------------------- | -------- | --------------------------------------------------------------------------- |
| `freecad-startup`          | Prompt   | Essential startup checklist and quick reference (recommended for auto-load) |
| `freecad://best-practices` | Resource | Comprehensive guidance on patterns, pitfalls, and workflows                 |
| `freecad-guidance`         | Prompt   | Task-specific guidance (partdesign, sketching, boolean, etc.)               |

### Claude Desktop / Claude Code Configuration

Add the `customInstructions` field to auto-load guidance on connection:

```json
{
  "mcpServers": {
    "freecad": {
      "command": "freecad-mcp",
      "env": {
        "FREECAD_MODE": "xmlrpc"
      },
      "customInstructions": "When connecting to FreeCAD, first invoke the 'freecad-startup' prompt to get essential guidance. For complex tasks, also read the 'freecad://best-practices' resource."
    }
  }
}
```

### Alternative: System Prompt Addition

If your MCP client doesn't support `customInstructions`, add this to your system prompt or initial message:

```text
Before working with FreeCAD:
1. Invoke the 'freecad-startup' prompt for essential guidance
2. For complex tasks, read the 'freecad://best-practices' resource
3. For specific tasks, use 'freecad-guidance' prompt with task_type parameter
```

### Manual Invocation

If auto-loading isn't configured, you can always ask the AI to:

- "Run the freecad-startup prompt"
- "Read the freecad://best-practices resource"
- "Get guidance for PartDesign" (uses freecad-guidance with task_type="partdesign")

### What the Guidance Provides

**freecad-startup prompt:**

- Session initialization checklist
- Critical rules for parametric parts
- Error prevention patterns
- Quick reference table for common tasks
- GUI vs headless mode considerations

**freecad://best-practices resource:**

- Version compatibility notes (FreeCAD 1.x API changes)
- Validation-first workflow patterns
- Common pitfalls and solutions
- Recommended workflows for different tasks
- Error recovery strategies

---

## GUI vs Headless Mode

FreeCAD can run in two modes, and the Robust MCP Server works with both:

| Feature                  | Headless Mode | GUI Mode |
| ------------------------ | ------------- | -------- |
| Object creation          | Yes           | Yes      |
| Boolean operations       | Yes           | Yes      |
| Export (STEP, STL, etc.) | Yes           | Yes      |
| Save documents           | Yes           | Yes      |
| Screenshots              | No            | Yes      |
| Object colors            | No            | Yes      |
| Object visibility        | No            | Yes      |
| Camera control           | No            | Yes      |
| Interactive selection    | No            | Yes      |

### Starting FreeCAD

**GUI Mode** (for interactive work with visual feedback):

```bash
# Using just commands (from source)
just freecad::run-gui

# Or start FreeCAD normally and click "Start Bridge" in the workbench
```

**Headless Mode** (for automation, CI/CD, or when you don't need visual feedback):

```bash
# Using just commands (from source)
just freecad::run-headless

# Or run directly with FreeCADCmd
FreeCADCmd ~/.local/share/FreeCAD/Mod/freecad/RobustMCPBridge/freecad_mcp_bridge/blocking_bridge.py
```

### Manual startup from source or AppImage

If you are not using the workbench or the `just` recipes, start the bridge from
the repository with the extracted FreeCAD 1.1.3 AppImage:

**GUI mode** (screenshots and visual feedback):

```bash
export FREECAD_BRIDGE_TOKEN="my-session-token"
export FREECAD_BRIDGE_TOKEN_FILE="$HOME/.config/freecad-mcp/my-session-token"
export FREECAD_MCP_TESTING=1          # optional, prints instance IDs to stderr
export FREECAD_XMLRPC_PORT=9875
export FREECAD_SOCKET_PORT=9876

mkdir -p "$HOME/.config/freecad-mcp"
echo "$FREECAD_BRIDGE_TOKEN" > "$FREECAD_BRIDGE_TOKEN_FILE"

~/freecad-appimage/squashfs-root/usr/bin/freecad \
  freecad/RobustMCPBridge/freecad_mcp_bridge/startup_bridge.py
```

**Headless mode** (no screenshots):

```bash
export FREECAD_BRIDGE_TOKEN="my-session-token"
export FREECAD_BRIDGE_TOKEN_FILE="$HOME/.config/freecad-mcp/my-session-token"
export FREECAD_MCP_TESTING=1
export FREECAD_XMLRPC_PORT=9875
export FREECAD_SOCKET_PORT=9876

~/freecad-appimage/squashfs-root/usr/bin/freecadcmd \
  freecad/RobustMCPBridge/freecad_mcp_bridge/blocking_bridge.py
```

Verify the bridge is listening with a quick ping:

```bash
python3 -c "
import xmlrpc.client
p = xmlrpc.client.ServerProxy('http://localhost:9875', allow_none=True)
print(p.ping())
print(p.get_instance_id())
"
```

---

## Next Steps

- [Quick Start](quickstart.md) - Create your first model with AI assistance
- [Connection Modes](../guide/connection-modes.md) - Detailed guide on different connection modes
