# Robust MCP Server Release Notes

## Unreleased

### Added

- **`add_sketch_arc_ellipse`**, and `symmetric` in `pocket_sketch`
- **Background jobs**: `get_job_status`, `wait_for_job`, `list_jobs` and, with unsafe tools enabled, `start_python_job`. They need the matching version of the Robust MCP Bridge
- **Assembly tools**: `export_verified_step`, `check_interferences`, `check_motion_clearance`, `get_parts_list`, `render_views` and `export_html_viewer`
- **Fabrication tools**: `create_cut_dxf`, `export_face_dxf`, `inspect_dxf`, `preview_dxf`, `calculate_flat_pattern` and `create_drill_template`
- **Structural analysis**: `run_static_analysis` (stress, deflection and safety factor), `run_modal_analysis` (natural frequencies) and `list_faces`. The analyses need Gmsh and CalculiX, in the PATH or in `FREECAD_GMSH_PATH` and `FREECAD_CCX_PATH`
- **`printer_volume` and `material` in `check_printability`**: whether the part fits in the printer, and its mass
- **`freecad_mcp.fabrication`**: Python library for drawing sheets, cutting DXF and templates. Drawings need the new `fabrication` extra
- **`freecad-bridge` command**: open FreeCAD with the bridge and run scripts in it from a terminal
- **Skills** for AI agents in `skills/`: `freecad-fabrication` and `qet` (electrical diagrams, in Spanish)
- **`build_part`**: draws a whole part in one call, from a list of boxes and cylinders to add and cut, and reports what each step changed. Made for models that run locally
- **Measures in the results**: PartDesign features and `boolean_operation` return `volume`, `solids` and `bounding_box`, so that a model without vision can check the part
- **`reversed` in `pocket_sketch`**: without it, a sketch on the plane of the pad could not cut the pad

### Fixed

- **`check_printability` did not see thin walls**: it compared the smallest side of the part, so a box with walls of 0.3 mm passed. It now measures through the material, and says where
- **Dependencies**: updated the packages with known vulnerabilities. `mcp` 2.2 or later is required
- **`create_datum_line` always left an invalid line**, because FreeCAD does not implement the attachment mode that it used
- **`draft_shapestring_to_sketch` lost the trimmed curves and holes of letters**, so the text could not be extruded. It now keeps the outlines and the chosen plane, or fails with the reason. `draft_shapestring` returns the internal name, which other tools accept
- **`get_console_output` was always empty**: it now reads the Report view, and fails if the session has no console history, as without interface
- **`inspect_object` failed with objects that point to others or have no shape**, such as booleans and Bodies
- **Axes and planes of the second Body and later were not found**: revolutions, grooves, patterns, mirrors, datums and drafts only worked in the first Body
- **`get_sketch_info` always gave 0 degrees of freedom**, so sketches without constraints looked fully constrained
- **The server ended if the working folder had a `.env` file of another program**
- **Requests that timed out in the queue ran later**: if FreeCAD was busy, the client got an error and the code still changed the document afterwards
- **`close_document(save_changes=True)` lost the changes if they could not be saved**: the document now stays open, and the tool fails with the reason
- **`recompute_document` reported success with broken objects**: it now lists them in `invalid_objects`
- **Names could run as code in FreeCAD**: an object, sketch or file name with braces was evaluated, even with the unsafe tools disabled. Names with quotes failed with a syntax error
- **Failed features were reported as created**: PartDesign features and `boolean_operation` now fail with the reason given by FreeCAD and leave nothing in the document. A cut that removes no material is also an error
- **Empty files were reported as exported**: the export tools now fail if an object does not exist or has no valid shape
- **Exports repeated the solid of each Body** when no object names were given and its last feature was visible
- **`fillet_edges` and `chamfer_edges` without a list of edges** always failed inside a Body
- **The server ended if FreeCAD was not open**: it now starts anyway, and connects when a tool is called
- **Exports displaced the pieces of assemblies**: `export_step`, `export_stl`, `export_3mf`, `export_obj` and `export_iges` ignored the placement of the groups that contain each object
- **`timeout_ms` over 30 seconds had no effect** in XML-RPC and socket modes
- **Timeouts reported no reason**: the message of the bridge was lost
- **Late answers over the socket** were taken as the answer to the next request

## Version 0.6.2 (2026-01-18)

No changes to the MCP server code itself. This release includes Docker image security improvements and repository restructuring.

### Added

- **Reproducible Docker builds**: Added `uv.lock` to Docker build context to ensure locked dependency versions for reproducible builds

### Changed

- **Repository restructured**: The standalone macros (Cut Object for Magnets, Multi Export) have been moved to dedicated repositories for independent release cycles and FreeCAD Addon Manager submission.

### Fixed

- **Docker security (CVE-2025-8869)**: Removed pip from runtime image (was vulnerable)
- **Docker security (GHSA-58pv-8j8x-9vj2)**: Removed setuptools from runtime image (jaraco.context vulnerability)

### Removed

- **Standalone macros**: `macros/Cut_Object_for_Magnets/` and `macros/Multi_Export/` moved to:
  - [freecad-macro-cut-for-magnets](https://github.com/spkane/freecad-macro-cut-for-magnets)
  - [freecad-macro-3d-print-multi-export](https://github.com/spkane/freecad-macro-3d-print-multi-export)

---

## Version 0.6.1 (2026-01-12)

Release notes for changes between v0.5.0-beta and v0.6.1.

### Added

- **Instance ID tracking**: Each server instance now has a unique UUID for identifying connections
- **Lifespan management**: Proper async lifecycle handling for bridge connections
- **Enhanced logging**: Improved startup logging with connection mode, transport type, and FreeCAD version
- **Connection validation**: Server validates FreeCAD bridge connection at startup with clear error messages

### Changed

- **Renamed from "FreeCAD MCP" to "Robust MCP Server"**: Reflects the broader scope and stability improvements
- **Bridge architecture refactored**: Cleaner separation between MCP server and FreeCAD bridge components
- **Plugin code moved to workbench**: The embedded FreeCAD plugin (`freecad_plugin/`) is now part of the separate Robust MCP Bridge Workbench addon
- **Simplified tool registration**: Tools now use consistent async patterns with typed callbacks
- **Export tools improved**: Better error handling and format validation for STEP, STL, 3MF, OBJ, IGES exports

### Removed

- **Docker detection fields**: Removed `in_docker` and `docker_container_id` from `get_mcp_server_environment()` tool (unreliable detection)
- **Embedded plugin code**: The `freecad_plugin/` directory moved to the workbench addon for cleaner separation

### Fixed

- **XML-RPC connection handling**: Improved timeout and retry logic for bridge connections
- **Console output capture**: More reliable capture of FreeCAD console messages
- **Type annotations**: Added proper type hints throughout for better IDE support

### Installation

```bash
# PyPI (recommended)
pip install freecad-robust-mcp

# Or with uv
uv tool install freecad-robust-mcp

# Docker (use 'latest' or a specific version tag)
docker pull spkane/freecad-robust-mcp:latest
```

### Upgrade Notes

- The server now requires the **Robust MCP Bridge Workbench** to be installed in FreeCAD (replaces the old Start MCP Bridge macro)
- Environment variable names unchanged (`FREECAD_MODE`, `FREECAD_SOCKET_HOST`, etc.)
- All existing MCP tools remain compatible
