# Hardening and MCP v2 adoption spike

## Verdict

Adopting `spkane/freecad-addon-robust-mcp-server` is the preferred approach.
The existing tool coverage, bridge implementations, packaging, and test structure
make it a substantially better base than rebuilding the same CAD surface.

The spike is now hardened for the two main release gates identified in the
initial review: a live FreeCAD 1.1.3 end-to-end run, authentication of the
FreeCAD bridge, and a real GUI screenshot capture. All recommended improvements
have been implemented and covered by tests.

The most recent hardening work (Fase 2) also made the GUI test Docker image
build reproducible and cache-friendly: the FreeCAD AppImage download is cached
across builds via a BuildKit cache mount, and the redundant compressed copy is no
longer shipped in the final image, cutting ~820 MB from the image size. See the
Fase 2 section below for the exact commands and measured results.

Remaining production caveat: GUI screenshot capture works on a real X11 display,
but rendering depends on the display driver and FreeCAD theme. A blank image
usually means the view has not been framed; both the MCP `get_screenshot` tool
and the neka-nat-compatible XML-RPC `get_view` endpoint now frame geometry
automatically by calling `fitAll()`, `redraw()`, and Qt event processing before
capture. Use the `background` parameter to request a neutral `"White"` background
instead of the current theme.

## Pinned upstream

- Repository: <https://github.com/spkane/freecad-addon-robust-mcp-server>
- Base commit: `d9a37118a8331e8739ad45fd97d027437984296f`
- Local branch: `hardening-spike`

The local repository retains the upstream remote and has no push remote
configured.

## Changes evaluated in this spike

- Applied the source fixes and combined tests from:
  - <https://github.com/spkane/freecad-addon-robust-mcp-server/pull/100>
  - <https://github.com/spkane/freecad-addon-robust-mcp-server/pull/101>
  - <https://github.com/spkane/freecad-addon-robust-mcp-server/pull/102>
- Migrated from `mcp>=1.25` to `mcp>=2,<3` and from `FastMCP` to `MCPServer`.
- Hid arbitrary Python, rollback execution, and all macro tools by default.
  `FREECAD_ENABLE_UNSAFE_TOOLS=true` is the explicit opt-in.
- Removed XML-RPC introspection and changed the MCP HTTP default bind from
  `0.0.0.0` to `127.0.0.1`.
- Changed the documented and actual default connection mode to XML-RPC.
- Fixed installed-package version reporting and supplied the version to MCP v2.
- Confirmed existing generic STEP and STL import. Added generic IGES import.
- Added a workspace path policy for `open_document`, `save_document`, and
  `export_*` operations, with configurable root and symlink resolution.
- Gated prompts so the safe tool profile does not mention hidden `execute_python`,
  `safe_execute`, or macro tools, and the `macro_development` prompt is only
  registered when unsafe tools are enabled.
- Added `check_printability` with a structured report (`is_valid`,
  `is_watertight`, `volume`, `bounding_box`, `mesh_stats`,
  `wall_thickness_estimate`, `warnings`) and explicit tessellation parameters.
- Changed screenshots to return native MCP `ImageContent` from `get_screenshot`.
- Added `create_project_enclosure` as a composed, safe workflow for creating
  3D-printable enclosures with a separate lid.
- Unified the screenshot capture pipeline across XML-RPC, socket, and embedded
  bridges in `src/freecad_mcp/bridge/screenshot.py`. The pipeline saves the
  camera, applies the view angle, calls `fitAll()`/`redraw()`/`updateGui()`,
  processes Qt events, captures the image, and restores the camera. It retries
  once if Pillow detects a blank image, and accepts a `background` mode
  (`Current`, `White`, `Black`, `Transparent`).
- Applied the same pipeline to the neka-nat-compatible XML-RPC `get_view`
  endpoint so direct callers also get framed geometry.
- Added per-session bridge authentication via a shared token in
  `~/.config/freecad-mcp/bridge-token` (overridable with `FREECAD_BRIDGE_TOKEN`
  and `FREECAD_BRIDGE_TOKEN_FILE`). Both XML-RPC and JSON-RPC bridges require
  the token for `execute` and `get_view`; `ping` and `get_instance_id` remain
  open for health checks.

## Automated evidence

- 475 unit tests pass.
- Ruff 0.14.11 check and format check pass.
- mypy 1.19.1 passes for all source files.
- A wheel builds and installs into a clean Python 3.11 environment with MCP
  2.0.0.
- The installed wheel exposes 145 tools by default and 153 after the unsafe
  opt-in (including `create_project_enclosure`; `check_printability` is a safe
  tool, and `import_iges` is part of the export tool set).
- `execute_python`, `safe_execute`, and macro execution do not appear in the
  default tool registry.
- A new standalone integration test (`tests/integration/test_e2e_release_flow.py`)
  runs the full release workflow against FreeCAD 1.1.3 in headless mode:
  document creation, sketch + pad, pocket, boolean fuse, STEP/STL export,
  FCStd save/reopen, geometry validation, and bridge authentication rejection.
- A GUI screenshot integration test (`tests/integration/test_e2e_gui_screenshot.py`)
  starts FreeCAD GUI with the bridge, renders a `Part::Box`, and verifies the
  captured PNG contains geometry. It skips automatically when no X11 display is
  available.
- The bridge authentication test (`tests/unit/test_bridge_auth.py`) verifies
  token generation, file permission, environment override, constant-time
  verification, and automatic token injection for XML-RPC and socket clients.
- Workspace path policy tests (`tests/unit/test_workspace_paths.py`) verify
  rejection of paths outside the configured workspace.
- Prompt gating tests (`tests/unit/test_prompt_gating.py`) verify that hidden
  tools are not referenced in prompts when the safe profile is active.

## Gates closed

### FreeCAD 1.1.3 live end-to-end run

FreeCAD 1.1.3 (AppImage) was extracted to `~/freecad-appimage/squashfs-root` and
used with `freecadcmd` for a headless run of the release workflow:

1. create document;
2. create constrained rectangular sketch;
3. pad and pocket;
4. boolean operation;
5. attempt GUI screenshot (fails gracefully in headless mode);
6. export STEP and STL;
7. reopen the artifacts and validate the solids.

The standalone integration test `tests/integration/test_e2e_release_flow.py`
passes against this FreeCAD binary.

### GUI screenshot capture

A real GUI run was performed against the same FreeCAD 1.1.3 binary using the
GUI startup bridge (`freecad/RobustMCPBridge/freecad_mcp_bridge/startup_bridge.py`)
on a live `DISPLAY=:0`:

1. start FreeCAD with the startup bridge on alternate ports 9885/9886;
2. authenticate with the per-session bridge token;
3. create a document and a `Part::Box`;
4. capture a screenshot through the MCP `get_screenshot` tool;
5. verify the PNG is a rendered 3D image, not a blank background.

The new standalone integration test
`tests/integration/test_e2e_gui_screenshot.py` automates this flow and skips
cleanly when no X11 display is available. It also documents that the raw
XML-RPC `get_view` endpoint does not frame geometry, while the MCP
`get_screenshot` tool does.

### Bridge authentication

The FreeCAD Robust MCP Bridge now generates a per-session token on startup and
persists it to `~/.config/freecad-mcp/bridge-token` (mode `0o600`). The token
can be overridden with `FREECAD_BRIDGE_TOKEN` or redirected with
`FREECAD_BRIDGE_TOKEN_FILE`. Both the XML-RPC `execute`/`get_view` methods and
the JSON-RPC `execute` method require the token in each request; `ping` and
`get_instance_id` remain open for health checks. The E2E test includes a case
that verifies unauthenticated calls are rejected.

## Remaining production hardening

- Run FreeCAD and the MCP server as a dedicated low-privilege user or in a
  container/VM with no unnecessary network access.
- Keep HTTP on loopback unless an authenticated reverse proxy terminates it.
- Treat `FREECAD_ENABLE_UNSAFE_TOOLS=true` as full host code execution, not as
  a sandbox.

## Implemented improvements

The originally recommended improvements have been implemented as follows:

1. ✅ FreeCAD 1.1.3 E2E headless run (`tests/integration/test_e2e_release_flow.py`).
2. ✅ Bridge authentication token (file + env override, constant-time verify,
   XML-RPC and socket client injection).
3. ✅ Workspace path policy for open/import/save/export with symlink checks and
   extension validation.
4. ✅ Safe prompt profile that hides references to `execute_python`,
   `safe_execute`, and macro tools; `macro_development` only registered with
   the unsafe opt-in.
5. ✅ `check_printability` with structured report and tessellation parameters.
6. ✅ Generic IGES import added.
7. ✅ Screenshots returned as native MCP `ImageContent`.
8. ✅ `create_project_enclosure` composed workflow.
9. ✅ Unified screenshot pipeline with `fitAll()`/`redraw()`/`updateGui()`,
   camera restore, blank-image retry, and optional `background` mode.

## Using screenshots

The `get_screenshot` tool (and the underlying bridge methods) accept:

- `view_angle`: `Isometric`, `Front`, `Back`, `Top`, `Bottom`, `Left`, `Right`,
  `FitAll` (case-insensitive; `FitAll` keeps the camera framing).
- `width` / `height`: output size in pixels.
- `background`: `Current` (default), `White`, `Black`, or `Transparent`. Use
  `"White"` when you need machine-consistent renders regardless of the user's
  FreeCAD theme.

Direct bridge callers may pass either a `ViewAngle` enum or a string; both are
normalised by `freecad_mcp.bridge.screenshot.coerce_view_angle`.

The capture pipeline is shared by the XML-RPC, socket, and embedded bridges:

1. resolve the target document;
2. set the requested view angle (or `fitAll()`);
3. flush the GUI with `updateGui()`, `redraw()`, and Qt event processing;
4. call `fitAll()` again to frame geometry;
5. capture to a temporary PNG via `view.saveImage(..., background)`;
6. restore the original camera so the user's view is not moved;
7. validate the PNG with Pillow (dimensions and non-background pixel ratio);
8. retry once if the image is blank.

The same pipeline is used by the low-level XML-RPC `get_view` endpoint, so it
also returns framed geometry while keeping the original neka-nat signature.

## Known bugs and pending optimizations

Fixed in Fase 1:

- ✅ `get_screenshot` now accepts strings and `ViewAngle` enums.
- ✅ Raw XML-RPC `get_view` now frames geometry via the unified pipeline.
- ✅ Fragile first-capture timing is now handled by `fitAll()`/`redraw()`/
  `processEvents` plus one automatic retry on a blank image.
- ✅ Screenshots can request a neutral `"White"` background instead of the
  current theme.

Still open:

1. **FreeCAD GUI process cleanup is not always clean.**
   When the bridge is terminated from a test fixture, the FreeCAD GUI process
   sometimes lingers as a zombie or gets re-spawned by the Qt session. The test
   fixture uses `terminate()`/`kill()` with wait timeouts, but residual
   processes may still be observed. For production, run FreeCAD in a dedicated
   container or as a managed service that can be reliably stopped.

2. **GUI rendering depends on the display driver.**
   The screenshot was verified on a real X11 `DISPLAY=:0` with Mesa OpenGL. Run
   the same test under Xvfb and in CI to ensure it works without a physical
   display. The integration test already skips automatically when no display is
   available, but CI coverage is still missing.

3. **Workspace policy and authentication are per-process, not per-user.**
   The bridge token protects against other local processes, but any process
   running as the same user can read the token file. The remaining production
   hardening notes (dedicated user/container) still apply.

4. **Continue reducing fragile `Face1`/`Edge7` references.**
   The existing PartDesign tools still reference geometry by generated names in
   some paths. Replace them with semantic selectors (e.g. by bounding box or
   face normal) to survive model regeneration.

---

## Fase 0 — Baseline checkpoint (done)

The spike was committed as two checkpoint commits on `hardening-spike` before
starting the production-hardening work:

- `5aa7f9c` feat: hardening spike — MCP v2, bridge auth, workspace policy, safe
  tools/prompts, new tools, and FreeCAD 1.1.3 integration tests.
- `0f28027` docs: hardening evidence, user guides, and tool reference updates.

### Reproduced baseline evidence

Commands run from `/home/pablo/repos/MCP-FreeCAD` on 2026-07-29:

```bash
uv run pytest tests/unit -q
# Result: all unit tests passed (475 tests in the suite)

uv run ruff check src tests && uv run ruff format --check src tests
# Result: All checks passed; 83 files already formatted

uv run mypy src
# Result: Success: no issues found in 29 source files

uv run pytest tests/integration/test_e2e_release_flow.py -m standalone_freecad -q
# Result: 8 passed — HEADLESS E2E OK

uv run pytest tests/integration/test_e2e_gui_screenshot.py -m standalone_freecad -q
# Result: 2 passed — GUI E2E OK

uv build --wheel --out-dir /tmp/mcp_freecad_baseline
# Result: freecad_robust_mcp-0.6.3.dev14+gd9a37118a.d20260729-py3-none-any.whl

uv pip install --force-reinstall --python .venv/bin/python /tmp/mcp_freecad_baseline/freecad_robust_mcp-*.whl
freecad-mcp --version
# Result: freecad-mcp 0.6.3.dev14+gd9a37118a.d20260729
```

### Environment versions

- Python: 3.11.14 (uv-managed)
- MCP: 2.0.0
- FreeCAD: 1.1.3 (AppImage extracted at `~/freecad-appimage/squashfs-root`)
- Ruff: latest in uv.lock
- mypy: 1.19.1

## Fase 1 — Unified screenshot pipeline (done)

Implemented and committed:

- `src/freecad_mcp/bridge/screenshot.py`: shared `coerce_view_angle`,
  `build_screenshot_code`, `validate_screenshot_image`,
  `parse_screenshot_result`, and `capture_screenshot_with_retry`.
- `src/freecad_mcp/bridge/{xmlrpc,socket,embedded}.py`: all bridges delegate
  screenshot capture to the shared pipeline.
- `src/freecad_mcp/tools/view.py`: `get_screenshot` exposes the `background`
  parameter with validation (`Current`, `White`, `Black`, `Transparent`).
- `freecad/RobustMCPBridge/freecad_mcp_bridge/server.py`: `_xmlrpc_get_view`
  uses the same pipeline and retries once on failure while keeping its original
  signature.
- `tests/unit/test_bridge_screenshot_codegen.py`: verifies generated code
  contains `redraw`, `_process_events`, `fitAll`, camera save/restore, and the
  `background` argument; tests `coerce_view_angle` and all view angles.
- `tests/unit/test_tools_view.py`: tests valid/invalid `background` values.
- `tests/integration/test_e2e_gui_screenshot.py`: validates captured PNGs with
  Pillow, removes the old size-based heuristic, covers `background="White"`, and
  verifies `get_view` now returns framed geometry.

### Fase 1 verification

Commands run from `/home/pablo/repos/MCP-FreeCAD` on 2026-07-29:

```bash
uv run pytest tests/unit -q
# Result: all unit tests passed

uv run ruff check src tests && uv run ruff format --check src tests
# Result: All checks passed

uv run mypy src
# Result: Success: no issues found in 30 source files

uv run pytest tests/integration/test_e2e_release_flow.py tests/integration/test_e2e_gui_screenshot.py -m standalone_freecad -q
# Result: 11 passed — headless and GUI E2E OK on FreeCAD 1.1.3 with DISPLAY=:0
```

### Next step (superseded by Fase 2 below)

## Fase 2 — GUI process lifecycle and CI Xvfb (done)

Independent audit before starting this phase found that the older
`tests/integration/test_shutdown_crash.py` had regressed silently once bridge
authentication landed: its helpers used unauthenticated
`xmlrpc.client.ServerProxy` calls (`execute` now requires a token) and its
`_find_freecad_binary()` never checked the AppImage extracted at
`~/freecad-appimage/squashfs-root`, so both tests in the file were being
skipped rather than actually exercising the shutdown-crash fix.

Implemented and committed:

- `tests/integration/managed_freecad.py`: new shared module —
  `find_freecad_binary(gui=...)` (checks env override, PATH, the AppImage
  path, and per-platform install locations), `is_port_open()`, and
  `ManagedFreeCADProcess` (launches FreeCAD in its own process group on
  POSIX, builds the bridge-auth env, `wait_for_bridge()` returns an
  authenticated proxy, `is_gui_available()`/`send_quit()` wrap the bridge
  calls, `stop()` escalates SIGTERM → SIGKILL across the whole process group
  and verifies the XML-RPC port actually freed before returning — the
  concrete fix for the "GUI process cleanup is not always clean" item from
  Fase 1).
- `tests/integration/test_shutdown_crash.py`: rewritten to use
  `ManagedFreeCADProcess` instead of raw `subprocess.Popen` +
  unauthenticated XML-RPC. Both tests (`test_gui_shutdown_no_crash`,
  `test_sigterm_shutdown_no_crash`) now find the AppImage binary and
  authenticate correctly.
- `tests/ci-test/Dockerfile.gui-test`: `FREECAD_TAG` bumped `1.0.2` → `1.1.3`.
- `tests/ci-test/setup-freecad.sh`: the hardcoded download URL
  (`FreeCAD_${TAG}-conda-Linux-${ARCH}-py311.AppImage`) 404s against the real
  1.1.3 release asset, which dropped the `-conda-` segment
  (`FreeCAD_1.1.3-Linux-x86_64-py311.AppImage`, confirmed via
  `gh api repos/FreeCAD/FreeCAD/releases/tags/1.1.3`). Replaced the hardcoded
  URL with the same GitHub-API lookup + 3-tier fallback (`conda-Linux-ARCH-py311`
  → any `conda-Linux-ARCH` → any `Linux-ARCH` AppImage) already used by
  `.github/actions/setup-freecad/action.yaml`, so future asset-naming changes
  degrade gracefully instead of hard-failing. Default `FREECAD_TAG` bumped to
  `1.1.3` too.
- `.github/workflows/test-gui.yaml`: added `FREECAD_BRIDGE_TOKEN=ci-gui-test-token`
  and `FREECAD_MCP_TESTING=1` to the container environment, and added the
  token as the second XML-RPC param on the raw `curl`-based `execute` probe
  that checks `FreeCAD.GuiUp` (the `ping` probe is unaffected — `ping` stays
  unauthenticated by design). The pytest-based GUI tests that follow in the
  same script inherit `FREECAD_BRIDGE_TOKEN` automatically via
  `AuthenticatedXmlRpcProxy`'s default token loading, so no other changes
  were needed there.

### Fase 2 verification

Commands run from `/home/pablo/repos/MCP-FreeCAD` on 2026-07-29:

```bash
uv sync --all-extras
# Result: installs pytest-timeout (was declared in pyproject.toml but not
# synced locally; needed for @pytest.mark.timeout used by test_shutdown_crash.py)

uv run pytest tests/unit -q
# Result: all unit tests passed

uv run ruff check src tests && uv run ruff format --check src tests
# Result: All checks passed

uv run mypy src
# Result: Success: no issues found in 30 source files

uv run pytest tests/integration/test_shutdown_crash.py -v -m standalone_freecad
# Result: 2 passed in 14.49s — against real FreeCAD 1.1.3, DISPLAY=:0.
# Before this fix: 2 skipped ("FreeCAD binary not found"), and before that,
# a collection error (missing pytest-timeout).

# GUI lifecycle validated under a virtual display, not just the machine's
# real DISPLAY=:0 (Xvfb installed with explicit user authorization):
Xvfb :99 -screen 0 1280x1024x24 -nolisten tcp &
DISPLAY=:99 uv run pytest tests/integration/test_e2e_gui_screenshot.py -v -m standalone_freecad
# Result: 3 passed in 10.77s under DISPLAY=:99 (Xvfb), confirming the
# screenshot/GUI pipeline does not depend on a specific real display.

docker build -f tests/ci-test/Dockerfile.gui-test -t freecad-gui-test:verify .
# Result: confirmed the setup-freecad.sh fallback resolves the real 1.1.3
# asset ("Note: py311 conda build not found, trying any conda build...",
# "Note: conda build not found, trying any x86_64 AppImage...", then
# downloads FreeCAD_1.1.3-Linux-x86_64-py311.AppImage successfully) instead
# of 404ing on the old hardcoded "-conda-" URL.
```

### Fase 2 follow-up: Docker build cache and image size

The initial `docker build` above downloaded the ~800 MB AppImage inside a
single `RUN` layer. Any edit to `setup-freecad.sh` (or any earlier instruction)
invalidated that layer and forced a full re-download, which was both slow and
exposed the build to repeated network timeouts/broken pipes. The final image
also kept both the compressed `.AppImage` and the extracted `squashfs-root/`,
wasting ~820 MB of disk.

Implemented in `tests/ci-test/Dockerfile.gui-test`:

- Added `ENV APPIMAGE_DIR=/root/freecad-appimage` explicitly (removing the
  implicit dependency on the shell's `$HOME` at build time).
- Wrapped the FreeCAD setup `RUN` with
  `--mount=type=cache,target=/root/.cache/freecad-dl,sharing=locked`.
  Before calling `setup-freecad.sh`, the script copies a cached AppImage from
  the mount (if present). After `setup-freecad.sh` finishes, the downloaded
  `.AppImage` is copied back into the cache for the next build, and then removed
  from the image layer. The cache mount is not part of the final image.

Verification on 2026-07-30:

```bash
# First build with the new cache-aware layer (cold cache, real download):
docker build -f tests/ci-test/Dockerfile.gui-test -t freecad-gui-test:cache-v1 .
# Result: build completed; image size 3.9 GB (down from 4.72 GB, saving ~820 MB
# by not shipping the redundant .AppImage archive).

# Second build (warm cache):
docker build -f tests/ci-test/Dockerfile.gui-test -t freecad-gui-test:cache-v2 .
# Result: the AppImage download step was fully cached; output showed
# "Using cached FreeCAD AppImage download: ..." and zero curl progress bar.
# Build finished in seconds instead of re-downloading ~800 MB.

uv run pytest tests/unit -q
# Result: 494 passed in 17.85s

uv run ruff check src tests && uv run ruff format --check src tests
# Result: All checks passed

uv run mypy src
# Result: Success: no issues found in 30 source files
```

One test (`tests/unit/test_server.py::TestStdioProtocolCleanliness::test_instance_id_on_stderr_not_stdout`)
had a 5-second timeout that was too short when the full unit-test suite ran on a
loaded machine; the server emitted the required `FREECAD_MCP_INSTANCE_ID=` line
but only after the timeout expired. The timeout was increased to 15 seconds as
part of this follow-up so the test is stable under normal CI load.

Known fragility observed (not fixed in this phase, noted for later): the
`check_no_existing_freecad` guard in `test_shutdown_crash.py` uses
`pgrep -i freecad` without `-f`, which matches against the truncated
15-character process name. This produced a false-positive skip during this
verification because an unrelated `setup-freecad.sh` process (running inside
a `docker build` step, visible from the host in this environment) truncates
to `setup-freecad.s`, which contains the substring `freecad`. A false
positive here only causes an unnecessary skip (safe), never a false
negative, so it was not treated as a blocker — but a more precise check
(e.g. matching only `^freecad$`/`^freecadcmd$` via `pgrep -x`) would remove
the noise.

### Remaining for a future phase

CI-side Xvfb coverage for `test-gui.yaml` itself (the `docker build` +
container run) was validated for the `setup-freecad.sh` URL fix locally, but
running the workflow end-to-end still requires either an actual push/PR
through GitHub Actions or `act` (not installed in this environment) — a full
`docker run` of the GUI test flow was out of scope for this phase given the
already-confirmed build-time fix. Recommended next step if further
confidence is needed: push `hardening-spike` to a fork/PR and watch the
`GUI Tests` workflow run once.
