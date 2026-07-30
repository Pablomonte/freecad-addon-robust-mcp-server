#!/bin/bash
# Persistent entrypoint for the FreeCAD + Robust MCP Bridge dev container.
#
# Starts Xvfb, openbox, x11vnc, websockify/noVNC and FreeCAD with the MCP bridge.
# Keeps running until SIGTERM/SIGINT, then forwards the signal to child processes.
#
# Security note: x11vnc runs without a password because the VNC port is only
# exposed inside the container; noVNC is bound to loopback on the host via
# `docker run -p 127.0.0.1:6080:6080`. Do NOT expose port 6080 to 0.0.0.0 or
# to the LAN without first adding VNC authentication.

set -euo pipefail

# ----------------------------------------------------------------------------
# Environment
# ----------------------------------------------------------------------------
export DISPLAY=:99
export QT_QPA_PLATFORM=xcb
export LIBGL_ALWAYS_SOFTWARE=1
export FONTCONFIG_FILE=/etc/fonts/fonts.conf
export FONTCONFIG_PATH=/etc/fonts
export FREECAD_TAG="${FREECAD_TAG:-1.1.3}"
export APPIMAGE_DIR="${APPIMAGE_DIR:-/root/freecad-appimage}"
export FREECAD_XMLRPC_PORT="${FREECAD_XMLRPC_PORT:-9875}"
export FREECAD_SOCKET_PORT="${FREECAD_SOCKET_PORT:-9876}"

XDG_RUNTIME_DIR=/tmp/runtime-root
export XDG_RUNTIME_DIR
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

# ----------------------------------------------------------------------------
# Locate the bridge startup script. Prefer a mounted repo at /workspace;
# otherwise fall back to the copy baked into the image.
# ----------------------------------------------------------------------------
BRIDGE_SCRIPT="/workspace/freecad/RobustMCPBridge/freecad_mcp_bridge/startup_bridge.py"
if [ ! -f "$BRIDGE_SCRIPT" ]; then
    BRIDGE_SCRIPT="/opt/freecad-bridge/RobustMCPBridge/freecad_mcp_bridge/startup_bridge.py"
fi
if [ ! -f "$BRIDGE_SCRIPT" ]; then
    echo "ERROR: MCP bridge startup script not found. Mount the repo at /workspace or rebuild the image."
    exit 1
fi
echo "Using bridge startup script: $BRIDGE_SCRIPT"

# ----------------------------------------------------------------------------
# Helper: start a process and record its PID
# ----------------------------------------------------------------------------
PIDS=()
start_bg() {
    local label="$1"
    shift
    echo "Starting $label..."
    "$@" &
    local pid=$!
    PIDS+=("$pid")
    echo "$label PID: $pid"
}

# ----------------------------------------------------------------------------
# Cleanup on shutdown
# ----------------------------------------------------------------------------
cleanup() {
    echo ""
    echo "Received shutdown signal, stopping child processes..."
    for pid in "${PIDS[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    sleep 1
    for pid in "${PIDS[@]}"; do
        kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    done
    exit 0
}
trap cleanup SIGTERM SIGINT

# ----------------------------------------------------------------------------
# Start X server and window manager
# ----------------------------------------------------------------------------
start_bg "Xvfb" Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp
sleep 2

start_bg "openbox" openbox
sleep 1

# ----------------------------------------------------------------------------
# Start VNC proxy stack
# ----------------------------------------------------------------------------
# VNC server inside the container (no password: only reachable via noVNC loopback)
start_bg "x11vnc" x11vnc -display :99 -forever -shared -nopw -rfbport 5900
sleep 1

# noVNC / websockify -> localhost:5900, listen on 6080 inside container
start_bg "websockify" websockify --web=/usr/share/novnc 6080 localhost:5900
sleep 1

# ----------------------------------------------------------------------------
# Start FreeCAD GUI with MCP bridge
# ----------------------------------------------------------------------------
mkdir -p /workspace/data
FREECAD_LOG="/var/log/freecad_bridge.log"
start_bg "FreeCAD+bridge" freecad "$BRIDGE_SCRIPT" > "$FREECAD_LOG" 2>&1

# Send synthetic X11 events while FreeCAD is running. FreeCAD GUI needs periodic
# user-like input to finish initialization and keep the Qt event loop responsive
# in a headless Xvfb session. Without this, tool calls that touch the GUI can
# deadlock. The loop stops automatically when FreeCAD exits.
(
    while pgrep -x freecad > /dev/null 2>&1 || pgrep -f startup_bridge.py > /dev/null 2>&1; do
        xdotool mousemove 500 400 click 1 key Escape 2>/dev/null || true
        sleep 1
    done
) &
XDOT_PID=$!
PIDS+=("$XDOT_PID")

# Wait for bridge XML-RPC port to respond
MAX_WAIT=120
BRIDGE_READY=0
for i in $(seq 1 "$MAX_WAIT"); do
    if curl -s --max-time 1 -X POST \
        -H "Content-Type: text/xml" \
        -d '<?xml version="1.0"?><methodCall><methodName>system.listMethods</methodName></methodCall>' \
        "http://localhost:${FREECAD_XMLRPC_PORT}" > /dev/null 2>&1; then
        echo "MCP bridge is ready after ${i}s!"
        BRIDGE_READY=1
        break
    fi
    if [ $((i % 10)) -eq 0 ]; then
        echo "Waiting for MCP bridge... (${i}s)"
    fi
    sleep 1
done

if [ "$BRIDGE_READY" -eq 0 ]; then
    echo "ERROR: MCP bridge did not become ready after ${MAX_WAIT}s"
    echo "--- last 40 lines of FreeCAD log ---"
    tail -40 "$FREECAD_LOG" || true
    cleanup
    exit 1
fi

echo ""
echo "============================================================"
echo "FreeCAD MCP dev container is running"
echo "  noVNC:  http://localhost:6080/vnc.html"
echo "  Bridge: XML-RPC localhost:${FREECAD_XMLRPC_PORT} (inside container only)"
echo "  Data:   /workspace/data"
echo "============================================================"
echo ""

# Keep container alive until signal
wait
