# Phase 7.1 — Guided Engineering Preparation

## Purpose

Replace a fragile sequence of raw geometry, Gmsh and boundary commands with a shared preparation service used by both the PEx terminal and desktop. The workflow retains eight common stages: Define, Model, Physics, Mesh, Solve, Verify, Explore and Deliver.

## User experience

### Terminal

- `pex prepare status PROJECT` gives an eight-stage readiness dashboard.
- `pex prepare wizard PROJECT` guides selection of a fluid region, inlet and outlet named surfaces, inlet velocity vector, outlet reference pressure and optional no-slip wall/thermal boundaries.
- `pex prepare geometry-check PROJECT` runs `gmsh SCRIPT -parse_and_exit` without an output file or mesh generation.
- `pex prepare check PROJECT --parse-geometry` creates a combined readiness and geometry-parse report.
- `pex model add-boundary` now exposes `--selection-id`, `--physics`, `--vector`, `--profile` and `--source-path`.

### Desktop

Engineering Model Studio has a Guided Preparation action that opens a four-page QWizard. It shares the terminal service and writes the same `engineering-model.json`, mesh profile and readiness report.

## Shared project artifacts

- `engineering-model.json`: canonical model and boundary references.
- `physics/physics-config.json`: guidance profile and physics instances.
- `mesh/mesh-profile.json`: global mesh settings and wall-layer design intent.
- `reports/geometry-parse-report.json`: read-only Gmsh parser output.
- `reports/preparation-readiness.json`: eight-stage readiness status and engineering findings.

## Engineering safeguards

1. Gmsh parser success is syntax/preflight evidence only.
2. Bounding-box containment/overlap screening is explicitly a warning, not a CAD Boolean or exact collision test.
3. Unassigned solids are flagged before mesh handoff.
4. Boundary records reference stable PEx named-selection IDs; semantic labels are not treated as persistent CAD face numbers.
5. The wizard never generates solver input or starts a solver.
6. A 3D tetrahedral mesh profile's wall-layer count remains intent unless a suitable 3D prism-layer-capable mesher has produced and verified actual layers.
7. Pressure reference convention, flow direction, wall assumptions and thermal conditions are exposed to user review.

## Readiness states

- `ready`: artifact or gate is present and the current basic checks passed.
- `attention`: artifact exists but review or additional evidence is required.
- `blocked`: a necessary prerequisite is missing or a hard reference error exists.
- `not_started`: the stage has not been configured or produced yet.

## Scope and next dependency

This release improves project preparation, not canonical solver generation. The next engineering milestone remains: CAD topology persistence → Boolean fragmentation → fluid/porous/solid conformal regions → physical mesh groups → canonical OpenFOAM 14 mapping. Only after generated cases pass structural and benchmark validation should solver handoff be enabled.
