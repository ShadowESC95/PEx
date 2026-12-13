# PEx 0.6.0 — OpenFOAM Foundation 14 model compiler

## Scope

PEx 0.6.0 introduces a deliberately bounded compiler from the canonical
`engineering-model.json` into a new OpenFOAM Foundation 14 single-region case.
It supports only:

- one fluid region;
- incompressible, laminar fluid flow;
- steady-state (`steadyState`) and transient (`Euler`) time schemes;
- uniform vector-velocity inlets;
- gauge-pressure outlets (converted from Pa to kinematic pressure using the
  region material density);
- no-slip wall patches; and
- symmetry/symmetryPlane patches; and
- models with no active gravity/body-force term (non-zero gravity vectors are
  rejected rather than ignored).

The canonical solver formulation must explicitly identify
`foamRun / incompressibleFluid` (or `incompressibleFluid`). Density and dynamic
viscosity must be finite and positive. Porous region properties, even if they
are placed on a fluid region, are rejected. The gravity vector must be zero;
non-zero body-force/gravity settings are rejected instead of being silently
omitted from the generated case.

An existing `constant/polyMesh` with the required mesh files is required. Run
Foundation 14 `checkMesh` yourself before compilation; the PEx compiler checks
mesh file presence, boundary-patch declarations and copy hashes, but does not
perform the topological or geometric checks made by `checkMesh`. The compiler
copies that mesh into a new output directory and generates `controlDict`, `fvSchemes`,
`fvSolution`, `physicalProperties`, `momentumTransport`, `0/U`, and `0/p`.
It does not generate geometry or mesh and does not execute a solver.

## Explicit non-support

Heat transfer, porous media, turbulence, radiation, species transport,
multiregion cases, fans/fan curves, non-uniform or tabulated boundary profiles,
parallel decomposition, CAD-to-mesh generation, body forces/gravity, and
automatic patch inference are not mapped in this release. The compiler rejects these inputs rather than
silently dropping them. The canonical model is not modified.

## Included example

The repository includes `examples/templates/openfoam_foundation14_laminar_duct`,
a small isothermal laminar duct model and matching `blockMeshDict`/patch map.
Copy it into `projects/`, run Foundation 14 `blockMesh` and `checkMesh` on
its `base-case`, then use the CLI commands below. The example uses explicit
zero gravity and no thermal or porous physics; it is separate from the Data
Centre reference. Its material and inlet values are illustrative and require
engineering review for real use.

## Boundary mapping contract

Create a patch-map skeleton:

```bash
pex openfoam patch-map-template PROJECT \
  --base-case PATH_TO_EXISTING_MESH_CASE \
  --output patch-map.json
```

Edit `boundary_bindings` so every PEx boundary ID maps to exactly one actual
mesh patch name, and every mesh patch is covered exactly once. The patch's mesh
type must agree with the PEx boundary kind. A human must review this map; the
compiler does not infer patch identity from geometry names.

Example:

```json
{
  "schema_version": 1,
  "adapter_id": "openfoam-foundation14",
  "boundary_bindings": {
    "<PEx-inlet-boundary-id>": "inlet",
    "<PEx-outlet-boundary-id>": "outlet",
    "<PEx-wall-boundary-id>": "walls"
  }
}
```

## Preview and generation

The compiler is no-write by default:

```bash
pex openfoam compile-model PROJECT \
  --base-case PATH_TO_EXISTING_MESH_CASE \
  --patch-map patch-map.json \
  --output PROJECT/runs/openfoam/generated-case
```

Only after reviewing the report should generation be applied:

```bash
pex openfoam compile-model PROJECT \
  --base-case PATH_TO_EXISTING_MESH_CASE \
  --patch-map patch-map.json \
  --output PROJECT/runs/openfoam/generated-case \
  --apply
```

The output path must not already exist, and its parent directory must already
exist. The base mesh is copied to a temporary sibling directory, checked against
SHA-256 hashes, and atomically published.
Only the copied case is written. The source mesh and canonical model remain
unchanged.

Verify the generated files and mesh hashes:

```bash
pex openfoam validate-generated PROJECT/runs/openfoam/generated-case
```

This verifies file integrity and generated-case structure. It is not a solver
syntax, convergence, physical-validation, or solver-execution certification.

## File/provenance contract

Every generated case contains `pex-openfoam-generation.json` with the adapter
identifier/version, model ID, source mesh hashes, copied mesh hashes, generated
file hashes, mapping decisions, assumptions, and an explicit
`solver_executed: false` flag.

The generated initial fields are uniform zero velocity and zero kinematic
pressure. This is a declared compiler default, not a claim that it is the
physically appropriate initial condition for every problem.

## Verification boundary

PEx 0.6.0 verifies model-scope constraints, material-property availability,
patch map completeness, patch compatibility, generated dictionary presence,
and SHA-256 integrity. The update's automated tests do not execute OpenFOAM.
Before production solver handoff is enabled, subsequent work must add
Foundation 14 dictionary parsing, controlled execution tests, conservation and
benchmark checks, and broader physics-specific mappings.

## Foundation 14 reference basis

The generated dictionary dialect is based on the OpenFOAM Foundation 14
`incompressibleFluid/pitzDailySteady` tutorial. In particular, its
`controlDict` selects `solver incompressibleFluid`, its `physicalProperties`
uses `viscosityModel constant` and `nu`, and its `0/U`, `0/p`, `fvSchemes`,
and `fvSolution` provide reference forms for the generated dictionaries.

- [Foundation 14 pitzDailySteady controlDict](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/pitzDailySteady/system/controlDict)
- [Foundation 14 laminar momentumTransport](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleVoF/damBreakLaminar/constant/momentumTransport)
- [Foundation 14 pitzDailySteady physicalProperties](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/pitzDailySteady/constant/physicalProperties)
- [Foundation 14 pitzDailySteady velocity field](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/pitzDailySteady/0/U)
- [Foundation 14 pitzDailySteady pressure field](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/pitzDailySteady/0/p)
- [Foundation 14 pitzDailySteady fvSchemes](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/pitzDailySteady/system/fvSchemes)
- [Foundation 14 pitzDailySteady fvSolution](https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/pitzDailySteady/system/fvSolution)

These references establish the dictionary conventions, not a claim that every
possible generated case has been parsed or executed by OpenFOAM. A local
Foundation 14 `foamDictionary` and solver smoke test remains required before
production solver handoff is enabled.
