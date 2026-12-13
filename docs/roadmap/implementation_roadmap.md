# Implementation roadmap

## Phase 0 — repository and contracts

- Freeze project root and naming rules.
- Implement Pydantic models and JSON Schemas for projects, assets, fields, runs and coupling definitions.
- Add environment probe and structured logging.
- Add a read-only case registration path for the existing data-centre v6 case.
- Add checks that prevent writes into registered source cases.

**Exit gate:** project manifest validates, existing case can be registered read-only, executable/version probe is captured, no solver case is modified.

## Phase 1 — first end-to-end single-solver workflow

- Implement OpenFOAM adapter for the installed Foundation version.
- Validate case structure and required files.
- Run a copied/derived working case only when an operation requires writes.
- Parse run logs, time directories, continuity/Courant data and energy-audit CSVs.
- Catalogue results and open them in ParaView.

**Exit gate:** repeatable CFD workflow with provenance and no changes to the reference case.

## Phase 2 — CAD, BIM and mesh pipeline

- FreeCAD macro/workbench adapter and STEP import/export.
- Bonsai IFC registration and metadata extraction.
- SALOME and Gmsh meshing adapters.
- Stable named-region mapping and mesh-quality validation.

**Exit gate:** regenerate a geometry/mesh derivative while preserving region IDs and the project coordinate frame.

## Phase 3 — additional solver backends

- Code_Saturne case adapter and independent CFD validation workflow.
- Elmer mesh/SIF/run adapter for solid conduction.
- Cross-solver field import and quantitative comparisons.

**Exit gate:** both solver backends can execute independently from a platform study definition and their results are traceable.

## Phase 4 — first coupled multiphysics workflow

- One-way CFD-to-solid thermal field transfer.
- Validate mesh mapping and integrated heat rate.
- Add Elmer feedback only after a stable custom participant/bridge is demonstrated.
- Evaluate OpenFOAM/preCICE against the exact installed OpenFOAM build.
- Add coupling iteration, residual histories, rollback and restart handling.

**Exit gate:** benchmarked conjugate heat transfer with interface heat-rate imbalance below a project-defined tolerance and repeatable time synchronization.

## Phase 5 — integrated GUI and productisation

- Model Builder tree, property editor, study wizard, run monitor and result browser.
- Material/physics libraries, parameter studies and report templates.
- Plugin SDK, version compatibility matrix and migration rules.
- Remote execution/HPC scheduler only after local workflows are stable.

## Phase 6 — advanced multiphysics

Potential later physics: radiation, structural mechanics, thermal stress, FSI, electromagnetics, acoustics, combustion/fire and optimisation. Each requires a solver backend, coupling contract, benchmark suite and user-facing limitations statement.
