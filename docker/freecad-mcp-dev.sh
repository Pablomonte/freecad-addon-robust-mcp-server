#!/bin/bash
set -euo pipefail
export PATH="/opt/mcp-venv/bin:/root/.local/share/mise/shims:/root/.local/bin:$PATH"
export PYTHONPATH="/workspace/src:${PYTHONPATH:-}"
cd /workspace
exec python -m freecad_mcp.server "$@"
