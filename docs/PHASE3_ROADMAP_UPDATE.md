# PEx roadmap update after Phase 3

## Phase 3 — Canonical parametric engineering model
Delivered in this bundle: solver-neutral typed schema, equipment/material/region/boundary references, validation, atomic persistence, terminal model commands, and a desktop Model Studio with a schematic XY viewport/property inspector.

## Phase 4 — Geometry kernel and named selections
Next target:
- CAD import (STEP/IGES/BREP) through a supported geometry kernel.
- Parametric construction and boolean operations.
- Topology repair/shape validity checks.
- Face/edge/volume selection sets with stable IDs.
- Coordinate systems and transformations.
- Geometry-to-region and geometry-to-boundary assignment with visual picking.
- Round-trip protection for imported source CAD.

## Phase 5 — Meshing adapters
- Gmsh adapter first, then SALOME and OpenFOAM-native meshing where appropriate.
- Mesh intent conversion from physical regions, named selections and local controls.
- Surface/volume mesh generation and format conversion.
- Mesh quality reports and interactive inspection.
- y+ and boundary-layer planning tied to the selected turbulence/near-wall approach.
- Mesh sensitivity study orchestration.

## Phase 6 — Physics and material system
- Versioned material library with source/provenance and temperature-dependent tables.
- Equation/model dependency graph.
- Initial and boundary condition templates by physics.
- Source-term dimensions and unit checking.
- Compatibility matrix by solver adapter and solver version.
- Explicit coupling interface definitions and preCICE mapping.

## Phase 7 — Solver mapping and run orchestration
- Per-adapter mapping report for every geometry, region, material, boundary, physics and numerical setting.
- Unsupported/approximated features are visible and require explicit acceptance.
- Generated case diff and immutable input manifest.
- Run lifecycle, resource monitoring, checkpoints, restarts and failure recovery.

## Phase 8 — Results, verification and reporting
- Native field-data readers and canonical field metadata.
- 3D viewport with contours, vectors, streamlines, slices, clipping and probes.
- XY charts, monitors, integrals and derived quantities.
- Conservation and residual evidence plus benchmark/measurement comparisons.
- Reproducible report builder with figures, assumptions, software versions, input hashes and review sign-off.

Phase 3 does not claim delivery of Phases 4–8. The architecture should keep the schema and UI independent of specific CAD, meshing and solver products.
