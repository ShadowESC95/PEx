# PEx roadmap update after Phase 4

## Phase 4 delivered

The shared engineering model now supports a parametric 3D solids viewport and named surface selections. Terminal and desktop share the same `engineering-model.json` sidecar. Gmsh OpenCASCADE is used for analytic `.geo` export and optional MSH4 volume meshing.

## Phase 4.1 — CAD import and topology-aware selections

- STEP, IGES and BREP import through a supported CAD kernel.
- Persistent source-file provenance, units and scale conversion.
- CAD body tree, assembly hierarchy and transform handling.
- Topology-aware named face/edge/vertex selections with stable names and remapping diagnostics.
- Boolean union, cut, intersection and fragment operations with explicit history.
- Geometry validity checks: solids, shells, open edges, self-intersections and non-manifold conditions.

## Phase 5 — Mesh workbench

- Gmsh/SALOME/OpenFOAM meshing adapter contracts.
- Local sizing fields, boundary layers, curvature and proximity refinement.
- Physical-group and patch mapping reports.
- Mesh statistics, quality histograms, section inspection and convergence-ready mesh families.
- Mesh readback and native visual inspection; solver conversion only through adapter capability checks.

## Phase 6 — Physics and material workbench

- Typed equation/constitutive model registry.
- Material library with temperature dependence, units, sources and uncertainty.
- Boundary-condition templates keyed by physics and solver capability.
- Explicit coupling graph, source-term definitions and dimensional analysis.
- Preset-to-expert progression without hiding expert controls.

## Phase 7 — Solver adapters

- OpenFOAM, Elmer and Code_Saturne project mappings.
- Reversible input-deck generation, dry-run diffs, schema validation and capability gating.
- Execution profiles, local process control, MPI, checkpoint/restart and scheduler interfaces.
- Solver log parsing and common result metadata.

## Phase 8 — Results and verification workbench

- Native 3D field rendering, slices, clipping, streamlines, vectors and isosurfaces.
- Graphing, probe/surface/volume extraction and animation.
- Conservation checks, mesh independence, benchmarks and experimental comparison.
- Reproducible report generation with assumptions, provenance and acceptance evidence.

## Phase 9 — Coupling, optimisation and scale-out

- preCICE coupling workflows and interface mapping.
- Parametric exploration, sensitivity, design-of-experiments and optimisation.
- Remote execution, HPC schedulers, artifact storage and reproducibility.

## Architecture rule

The terminal and desktop remain two presentations of the same services, project model, capability registry and workflow graph. Solver-specific details belong in adapters; the core model must not become an OpenFOAM-only configuration format.
