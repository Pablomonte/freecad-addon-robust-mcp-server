# Structural Analysis

Find out whether a part holds its load, how much it bends and at which frequencies it vibrates.

FreeCAD sends the shape, Gmsh meshes it and CalculiX solves it. Both run on the machine of the MCP server, so FreeCAD stays free meanwhile. The document does not change.

---

## Installing the Programs

```bash
sudo apt install gmsh calculix-ccx   # Debian and Ubuntu
```

Many FreeCAD packages include both. If they are not in the PATH, set `FREECAD_GMSH_PATH` and `FREECAD_CCX_PATH` to the executables. The Docker image does not include them.

## Stress and Deflection

```python
# Which faces are held, and which ones take the load?
await list_faces("Bracket")

await run_static_analysis(
    "Bracket",
    fixed_faces=["Face1"],
    loads=[{"faces": ["Face8"], "force": [0, 0, -50]}],
    material="PETG",
    print_direction=[0, 1, 0],
)
```

Forces are in newtons and add up to the given total. Use `pressure_mpa` for a pressure that pushes into the material, and `acceleration=[0, 0, -9.81]` for the weight of the part. Everything is in global coordinates.

Face names change when the model changes: call `list_faces` again after each edit.

## Reading the Result

- `safety_factor` is the strength divided by the highest stress. Under 1 the part yields.
- `max_at_support` tells that the highest stress is at a clamp. A perfectly rigid support exaggerates it: compare with `max_von_mises_away_from_supports_mpa`.
- `applied_force_n` and `reaction_n` must cancel out.
- Repeat with half the `element_size_mm`. If the stress keeps growing, there is a sharp inner corner, where the calculation has no limit: add a fillet.

## Vibration

```python
await run_modal_analysis("Bracket", fixed_faces=["Face1"], modes=5)
```

Keep the frequencies away from those of the machine: `rpm / 60`, and that value times the number of blades of a fan.

## Materials

| Name                | Density (kg/m³) | Stiffness (MPa) | Poisson | Yield (MPa) | Between layers |
| ------------------- | --------------- | --------------- | ------- | ----------- | -------------- |
| `PLA`               | 1240            | 3500            | 0.36    | 50          | 0.7            |
| `PETG`              | 1270            | 2100            | 0.38    | 45          | 0.7            |
| `ABS`               | 1050            | 2100            | 0.37    | 38          | 0.6            |
| `ALUMINIUM_6061_T6` | 2700            | 69000           | 0.33    | 276         | 1              |
| `STEEL_S235`        | 7850            | 210000          | 0.30    | 235         | 1              |
| `STAINLESS_304`     | 8000            | 193000          | 0.29    | 205         | 1              |

These are typical values. Replace them with those of the supplier: `material_properties={"yield_strength_mpa": 42}`.

Printed layers separate before the plastic breaks. Without `print_direction`, the weaker strength counts in every direction. With it, the tension that pulls the layers apart is compared with the strength between them. Shear between layers is not checked.

## Limits

- One solid per analysis, without contact, bolts, buckling, fatigue nor creep. PLA creeps under constant load.
- Printed parts count as solid. With partial infill they are weaker.
- It does not replace a test when a failure may hurt someone.

## Accuracy

`tests/integration/test_e2e_analysis.py` compares with known formulas: deflection and first frequencies of a cantilever bar (2 to 3%), and expansion and stress of a tube under pressure (1 to 2%).
