# PEx Engineering Model Schema — v1

`engineering-model.json` is a sidecar in the PEx project directory. It complements (does not replace) `pex-workspace.json` during this migration phase. The guided `pex guide` wizard now creates or opens this canonical sidecar after saving the shared workflow form.

## Root entities

| Collection | Meaning | Key links |
|---|---|---|
| `geometry` | Parametric primitives and placement | referenced by equipment, regions, boundaries and mesh controls |
| `equipment` | HVAC and engineering equipment performance records | optional `geometry_id` |
| `materials` | SI material properties and provenance | referenced by regions |
| `regions` | Fluid, solid or porous physical domains | material and geometry IDs |
| `boundaries` | Named physics boundary conditions | region and geometry IDs |
| `physics` | Active governing phenomena and model choices | validated against region and boundary inventory |
| `mesh` | Global and local discretisation intent | optional geometry/region references |
| `solver` | Adapter, formulation, numerics and execution intent | not an execution request |
| `verification` | Acceptance thresholds and evidence requirements | applies to later run/validation artefacts |

## Coordinate and unit contract

- Cartesian, right-handed coordinate system.
- SI is mandatory in v1; dimensional field names include `_m`, `_pa`, `_w`, `_kg_m3`, `_s`, etc.
- Position values locate geometry origins in metres. Rotation is represented in degrees with explicit `x_deg`, `y_deg` and `z_deg` components. Gravity and boundary vectors use dimension-neutral vector components with units defined by their containing fields.
- `BoxGeometry` dimensions are length (X), width (Y), height (Z).
- `CylinderGeometry` records radius, height and principal axis.
- Geometry IDs are stable UUIDs so downstream mesh and solver adapters can refer to model entities without name-based matching.

## Boundary record contract

A boundary records the physical meaning separately from a future solver patch name. It stores region ID, geometry IDs, boundary kind, physics domain, condition, physical quantity, scalar/vector value, units, profile type and optional data source path. A future adapter must map this combination explicitly and report unsupported combinations.

## Physics contract

Physics is selected as a set of model IDs (`fluid_flow`, `heat_transfer`, `structural_mechanics`, `electromagnetics`, `species_transport`, `radiation`, `porous_media`, `acoustics`). More detailed constitutive and closure models are recorded separately. v1 supports descriptive expert notes and structured source/coupling placeholders; it does not compile arbitrary equations.

## Compatibility and migration

The model schema has its own `schema_version`. The first open of a legacy PEx workspace imports the envelope, equipment, regions, boundaries and common mesh/physics/solver settings on a best-effort basis, then writes a separate `engineering-model.json`. The original workspace file and solver case remain unchanged.
