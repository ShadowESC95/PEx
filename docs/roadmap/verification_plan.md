# Verification and validation plan

The platform is not validated merely because a solver exits with code zero.

## Platform software tests

- Manifest/schema validation and version migration.
- Path safety: registered source cases cannot be overwritten.
- Adapter probe and command construction tests.
- Log parsing tests using archived representative logs.
- Field metadata, units and coordinate-transform tests.
- Mesh/region mapping and missing-group detection.
- Workflow restart and failure-recovery tests.

## Physics verification

- Analytic heat conduction benchmarks for Elmer.
- Canonical CFD cases for OpenFOAM and Code_Saturne.
- Mesh refinement and time-step sensitivity.
- Conservation of mass, energy and interface heat rate.
- Cross-solver comparisons only on matched geometry, boundary conditions, material models and turbulence assumptions.

## Data-centre reference benchmark

Use the existing v6 case as a read-only reference. It is a transient OpenFOAM buoyant-flow model with porous rack zones and heat sources. Its 8 s completion and energy audit are useful regression data, but do not constitute full physical validation, steady convergence, mesh independence or experimental calibration. The platform must preserve those qualifications when importing the study.

## Acceptance rule

Every validation report states: model assumptions, solver version, mesh, time step, convergence evidence, conservation residuals, numerical uncertainties, and what was not validated.
