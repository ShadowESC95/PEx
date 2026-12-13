# Laminar rectangular duct — Foundation 14 compiler starter

This is a small, solver-neutral PEx project model intended to exercise the
PEx 0.6.0 OpenFOAM Foundation 14 compiler. It is not part of the Data Centre
example.

## Model

- One air-filled fluid region, 1.0 m × 0.1 m × 0.1 m.
- Laminar, incompressible, isothermal fluid flow.
- Uniform inlet velocity: 0.01 m/s in +x.
- Gauge-pressure outlet: 0 Pa.
- No-slip walls.
- No buoyancy, gravity/body force, heat transfer, porous media, turbulence,
  or other coupled physics.
- Illustrative air properties: density 1.225 kg/m³ and dynamic viscosity
  1.81 × 10⁻⁵ Pa·s.

The hydraulic diameter of the square section is 0.1 m. With the illustrative
properties and inlet speed, the Reynolds number is approximately 68. This is
only a regime-screening estimate, not a validation result.

## Use from a copy

Copy this template into a user project so `blockMesh` creates the mesh in the
working project, not in the installed template:

```bash
export PEX_ROOT="$HOME/Desktop/PEx"
export PROJECT="$PEX_ROOT/projects/laminar-duct-study"

mkdir -p "$PEX_ROOT/projects"
cp -a "$PEX_ROOT/examples/templates/openfoam_foundation14_laminar_duct" "$PROJECT"
cd "$PEX_ROOT"

blockMesh -case "$PROJECT/base-case"
checkMesh -case "$PROJECT/base-case"
```

Then preview the canonical model mapping:

```bash
mkdir -p "$PROJECT/runs/openfoam"

.venv/bin/pex openfoam compile-model "$PROJECT" \
  --base-case "$PROJECT/base-case" \
  --patch-map "$PROJECT/patch-map.json" \
  --output "$PROJECT/runs/openfoam/compiled-laminar-duct"
```

Review the printed mappings and assumptions. To generate a new isolated case:

```bash
.venv/bin/pex openfoam compile-model "$PROJECT" \
  --base-case "$PROJECT/base-case" \
  --patch-map "$PROJECT/patch-map.json" \
  --output "$PROJECT/runs/openfoam/compiled-laminar-duct" \
  --apply

.venv/bin/pex openfoam validate-generated \
  "$PROJECT/runs/openfoam/compiled-laminar-duct"
```

The output path must not already exist. The generated case copies the mesh
and writes the supported Foundation 14 dictionaries. PEx does not run the
solver. For runtime testing, first parse all generated dictionaries with the
local Foundation 14 `foamDictionary`, then run a separately controlled smoke
test in this new generated case. Do not use the template to overwrite a source
case or a previous run.

## Limits

This example does not validate the accuracy of the assumed material properties,
mesh convergence, boundary realism, or solver convergence. It only demonstrates
a narrow and explicit model-to-case compilation path. The current PEx Data
Centre example is outside this compiler's supported physics scope.
