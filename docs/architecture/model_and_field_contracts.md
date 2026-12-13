# Model and field contracts

## Project model objects

- `Project`: project UUID, name, revision, SI unit policy, global coordinate frame, asset registry.
- `GeometryAsset`: source path, source application, source hash, units, coordinate transform, named entities.
- `Region`: stable UUID, name, entity kind (`volume`, `surface`, `edge`, `point`), physical role, source GUIDs, solver-local IDs.
- `Material`: material identifier, property models, SI units, temperature validity range and data provenance.
- `PhysicsInterface`: physical model, active regions, equations/model options, boundary conditions and source terms.
- `MeshAsset`: source, generator, order, element types, named groups, quality summary, hash.
- `Study`: study type, time/parameter ranges, solver selection, tolerances and dependencies.
- `CouplingInterface`: participant, region, exchanged field, direction, mapping, timing and convergence settings.
- `RunRecord`: exact inputs, commands, versions, logs, status and output assets.

## Field record

Every exchanged or imported field must carry at least:

```yaml
name: temperature
quantity: thermodynamic_temperature
rank: scalar
association: cell             # node | cell | face | integration_point
unit: K                       # canonical SI unit
mesh_id: mesh-fluid-001
region_ids: [fluid-domain]
coordinate_frame: room-xyz
components: 1
time_value: 8.0
 time_unit: s
source_solver: openfoam
source_field: T
interpolation: none
```

The YAML snippet is illustrative; production schema validation must reject unknown or malformed fields. No implicit unit conversion, vector rotation or cell-to-node interpolation is permitted.

## Conservation and mapping checks

For each field transfer, record:

- source and destination support sizes;
- unmapped fraction and mapping coverage;
- min/max and NaN/Inf counts before and after mapping;
- integral of conserved quantities before and after mapping;
- interpolation error estimate where available;
- coordinate transform applied;
- field dimensions and units.

Heat-transfer interfaces should compare integrated heat rate on both sides. Mass and momentum interfaces should include the corresponding flux checks. The coupling algorithm must not silently correct a non-conservative map.
