#!/bin/bash
# Start the FreeCAD MCP development container.
#
# The repo root is mounted at /workspace so the bridge starts from the working
# tree (any edit to freecad/RobustMCPBridge is reflected immediately). User
# projects are mounted at /workspace/data.
#
# Usage:
#   ./docker/run-dev.sh
#
# Stop:
#   docker stop freecad-mcp-dev

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
WORKSPACE_DIR="${FREECAD_WORKSPACE:-${HOME}/freecad-projects}"

mkdir -p "$WORKSPACE_DIR"

echo "Starting freecad-mcp-dev..."
echo "  Repo mounted at: /workspace"
echo "  Data mounted at: /workspace/data (${WORKSPACE_DIR})"
echo "  noVNC will be available at: http://localhost:6080/vnc.html"

# Remove previous container if it exists
if docker ps -a --format '{{.Names}}' | grep -qx freecad-mcp-dev; then
    echo "Removing existing freecad-mcp-dev container..."
    docker rm -f freecad-mcp-dev >/dev/null 2>&1 || true
fi

docker run -d --name freecad-mcp-dev \
  -p 127.0.0.1:6080:6080 \
  -v "${REPO_ROOT}:/workspace" \
  -v "${WORKSPACE_DIR}:/workspace/data" \
  freecad-mcp-dev

echo ""
echo "Container started. View logs with:"
echo "  docker logs -f freecad-mcp-dev"
echo ""
echo "Open noVNC in your browser:"
echo "  http://localhost:6080/vnc.html"
