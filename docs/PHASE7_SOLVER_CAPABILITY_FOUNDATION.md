# Phase 7 — Solver Capability Foundation

## 1. Purpose

Phase 7 establishes a formal distinction between:

1. what an upstream solver may natively support;
2. what PEx has actually mapped from its canonical engineering/physics model;
3. what has been tested and verified for a particular solver version, mesh format and operating environment.

This distinction prevents a common and dangerous category error: a solver's advertised capability does not mean PEx can generate a correct case for it.

## 2. Solver adapter catalogue

Current screening profiles:

| Adapter ID | Solver family | Current PEx status | What this release can do |
|---|---|---|---|
| `openfoam-foundation14` | OpenFOAM Foundation 14 | Existing-case adapter, limited | Discover `foamRun`/`foamVersion`; screen capability catalogue; existing PEx workflows continue to inspect, validate, restart, run and extract selected engineering results from prepared OpenFOAM cases |
| `elmer-fem` | Elmer FEM | Probe only; no canonical map | Discover `ElmerSolver`/`ElmerGrid`; record upstream candidate physics; no SIF generation |
| `code-saturne` | Code_Saturne | Probe only; no canonical map | Discover `code_saturne`; record upstream candidate physics; no generated setup or case |

The capability lists are candidate screening data. They are not a promise that a given executable build contains every module or supports every selected formulation.

## 3. Capability screening

```bash
.venv/bin/pex solver catalog
.venv/bin/pex solver probe
.venv/bin/pex solver probe --adapter openfoam-foundation14
.venv/bin/pex solver select projects/ventilation-study --adapter openfoam-foundation14
.venv/bin/pex solver check projects/ventilation-study
```

The probe checks executable discovery using `PATH` and known environment-root `bin` folders. It does not execute solver binaries, inspect plugin/module registries, determine runtime compatibility, or prove that the configured mesh can be read.

The selection record is stored at `solver/adapter-selection.json`.

## 4. Canonical mapping status

A solver profile includes:

- adapter ID and display name;
- version family/environment hints;
- candidate executable names;
- candidate native physics list;
- integration maturity;
- PEx-verified canonical mapping list;
- existing PEx workflow evidence;
- mesh and parallel notes;
- sources and explicit limitations.

In this release, the `pex_verified_canonical_mappings` lists are empty. Therefore the compatibility report never labels canonical engineering-model export as ready. This is intentional: the existing OpenFOAM adapter operates on prepared cases and is not yet a general mapping from arbitrary `engineering-model.json` inputs.

## 5. Adapter contract planned for the next implementation increment

A production adapter should implement a capability descriptor and explicit mapping operations:

```text
probe_environment() -> EnvironmentReport
capabilities() -> SolverCapabilities
validate_model(model, physics, mesh) -> MappingFindings
map_geometry_and_regions(...) -> NativeGeometry/RegionMap
map_materials(...) -> NativeMaterialMap
map_boundaries(...) -> NativeBoundaryMap
map_physics_and_sources(...) -> NativePhysicsConfiguration
write_case(...) -> CaseManifest
validate_case(...) -> NativeValidationReport
run(...) -> RunHandle
collect_results(...) -> CanonicalResultSet
```

Each mapping must identify supported and unsupported input fields, unit transformations, assumptions, default substitutions and source provenance. A mapping must not silently drop unsupported user inputs.

The adapter must declare its version and evidence. Capability tests should use small reference cases and test exact outputs, not only command availability.

## 6. Planned mapping gates

Before a solver adapter can claim a canonical physics mapping:

1. The input model schema and each field's dimensions/units are documented.
2. Geometry topology and named physical groups resolve unambiguously.
3. Every required material and constitutive property maps to a native field with verified units.
4. Every boundary condition and source term maps to a supported native object, or is explicitly rejected.
5. Numerical schemes and solver defaults are explicit and reproducible.
6. A generated case passes native dictionary/input validation.
7. Reference benchmark outputs are compared using tolerances and quantity-of-interest checks.
8. The adapter reports the exact solver build, environment and mesh generation path.

Only after those gates pass should the relevant model/formulation appear in `pex_verified_canonical_mappings`.

## 7. preCICE as a coupling backend

The coupling backend catalogue distinguishes a project-level coupling definition from an implemented participant adapter. The current `precice` profile records coupling schemes and data-mapping choices but does not write `precice-config.xml` or connect OpenFOAM/Elmer/Code_Saturne to preCICE.

The coupling definition includes:

- two physics participant instances;
- source and target regions;
- optional persistent named interface surface;
- exchanged field names and units;
- mapping method and mapping constraint;
- serial/parallel and explicit/implicit scheme;
- time window and iteration/convergence metadata.

PreCICE uses participant adapters and mesh/data declarations on each side. Actual support is adapter-specific. The future PEx coupling adapter must verify that the participating solver APIs expose the fields and mesh entities required for the selected mapping.

## 8. Desktop workflow

The Engineering Model Studio's **Physics & Solver Workbench** lets the user select a solver family, review candidate physics, inspect PEx mapping gaps and probe executable paths. The screen is deliberately labelled as catalogue-level screening.

## 9. Non-goals of this release

This foundation does not:

- generate OpenFOAM dictionaries, Elmer SIF or Code_Saturne setup files;
- run a solver as part of the capability probe;
- create preCICE configuration or launch coupled participants;
- claim support based only on native upstream capability;
- certify numerical convergence or physical validation.

Those belong to later adapter and verification releases.
