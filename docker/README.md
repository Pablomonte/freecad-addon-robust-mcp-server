# FreeCAD MCP development container

Persistent single-container development environment for the FreeCAD Robust MCP
Bridge. It bundles FreeCAD GUI, the MCP bridge, Xvfb, openbox, x11vnc and noVNC
so you can edit the model by hand in a browser while the AI agent drives the same
FreeCAD session through the MCP bridge.

**Scope**: this is intended for local use on your own machine. Only port `6080`
(noVNC) is published, and only on loopback (`127.0.0.1`). The MCP bridge itself is
**not** exposed to the host; `freecad-mcp` is launched on demand with
`docker exec -i freecad-mcp-dev freecad-mcp`, which runs inside the container's
network namespace and connects to `localhost:9875` internally.

> **Security warning**: do not change the bind to `0.0.0.0:6080` or expose it to
> a LAN without first adding VNC authentication. Anyone who reaches the port can
> interact with FreeCAD and, if `FREECAD_ENABLE_UNSAFE_TOOLS=true` is set, execute
> arbitrary code on the host through the bridge.

## Requirements

- Docker with BuildKit enabled (default on recent Docker versions).
- `tests/ci-test/Dockerfile.gui-test` must already have been built and tagged
  `freecad-gui-test:latest`.

## Build

```bash
cd /home/pablo/repos/MCP-FreeCAD

# 1. Build the base GUI-test image (reuses cached AppImage download if available)
docker build -f tests/ci-test/Dockerfile.gui-test -t freecad-gui-test:latest .

# 2. Build the dev image on top
docker build -f docker/Dockerfile.dev -t freecad-mcp-dev .
```

## Run

```bash
./docker/run-dev.sh
```

This starts a detached container named `freecad-mcp-dev` and mounts:

- the repository root at `/workspace` (so edits to `freecad/RobustMCPBridge`
  take effect immediately), and
- `${FREECAD_WORKSPACE:-$HOME/freecad-projects}` at `/workspace/data`.

Watch the logs:

```bash
docker logs -f freecad-mcp-dev
```

Open noVNC in your browser:

```text
http://localhost:6080/vnc.html
```

You should see the FreeCAD desktop with the bridge running. Interact with it with
mouse and keyboard as with a normal FreeCAD window.

## Stop

```bash
docker stop freecad-mcp-dev
```

The entrypoint forwards `SIGTERM` to Xvfb, openbox, x11vnc, websockify and
FreeCAD, so the container should exit cleanly without leftover processes.

## Claude / MCP client configuration

Add this server to your `.mcp.json` (Claude Code) or
`claude_desktop_config.json` (Claude Desktop):

```json
{
  "mcpServers": {
    "freecad": {
      "command": "docker",
      "args": ["exec", "-i", "freecad-mcp-dev", "freecad-mcp"]
    }
  }
}
```

`docker exec -i` runs `freecad-mcp` inside the running container. Because the
process is inside the container network namespace, it connects to the bridge on
`localhost:9875` without that XML-RPC port ever being published on the host.

## Verifying the shared session

1. Ask the agent to create a simple object, e.g.:
   > "Create a 10 mm cube named TestCube"
2. Watch the cube appear live in the browser at `http://localhost:6080/vnc.html`
   without refreshing.
3. In the browser, select the cube with the mouse and move it.
4. Ask the agent:
   > "What is the current position of TestCube?"
5. The agent should report the updated position, proving that the hand-edited
   model and the MCP-driven model are the same FreeCAD document.

## Files

- `Dockerfile.dev` — dev image definition, layered on top of
  `freecad-gui-test:latest`.
- `entrypoint-dev.sh` — starts and supervises Xvfb, openbox, x11vnc,
  websockify/noVNC and FreeCAD+bridge.
- `run-dev.sh` — one-liner `docker run` wrapper.
