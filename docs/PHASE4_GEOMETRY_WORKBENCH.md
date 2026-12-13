# PEx Phase 4 — 3D Geometry Workbench

## Purpose

Phase 4 moves the PEx engineering model from a plan-view-only inventory to an interactive 3D parametric geometry workflow. It preserves one canonical engineering model for the terminal and desktop interfaces.

## Included capabilities

- 3D isometric viewport for parametric boxes and cylinders.
- Orbit, pan and zoom controls.
- Face picking using stable semantic labels.
- Editable dimensions, position, orientation and cylinder axis.
- Named surface selections that can be referenced by boundary conditions.
- Schema v1 to v2 additive migration; existing v1 sidecars remain readable.
- Gmsh OpenCASCADE `.geo` export for box and cylinder primitives.
- Physical volume groups from physical regions, a catch-all physical surface group, and supported named surface groups.
- Optional Gmsh 3D mesh generation through the installed command-line executable.

## Important engineering boundaries

The PEx viewport uses a lightweight tessellation of the parametric primitives. It is an interactive engineering preview/editor, not a full B-rep CAD kernel. Analytic solids are produced by Gmsh OpenCASCADE during `.geo` processing.

The current primitive library contains boxes and cylinders. STEP/IGES import, Boolean fusion/cut/fragment, defeaturing, CAD healing, complex lofts, splines and imported topology are not yet part of this phase.

Named selections use semantic labels such as `x_min`, `z_max`, `cap_min` and `lateral`. These are model-level selection descriptors, not raw CAD kernel face numbers. The Gmsh exporter resolves axis-aligned box faces and unrotated cylinder end caps with geometric bounding-box queries. Rotated box faces and curved cylinder lateral faces are deliberately not emitted as physical groups until a topology-aware resolver exists. Such selections are retained in the model and called out in `.geo` comments rather than exported incorrectly.

The `.geo` exporter creates separate solids. It does not Boolean-fragment intersecting or touching bodies. Review bodies, interfaces, physical groups and geometry in Gmsh before meshing. Successful mesh generation is not mesh-quality validation, solver compatibility verification or physical validation.

## Terminal commands

```bash
pex model geometry inspect PROJECT
pex model geometry faces PROJECT "Geometry name"
pex model geometry select PROJECT --name "Supply" --geometry "Room envelope" --faces x_min
pex model geometry remove-selection PROJECT "Supply"
pex model geometry export-gmsh PROJECT --output geometry/model.geo
pex model geometry mesh-gmsh PROJECT --output mesh/model.msh
pex model geometry studio PROJECT
```

`mesh-gmsh` requires a working `gmsh` executable on `PATH` or an explicit `--executable` path. It writes MSH4 and reports the Gmsh process result; it does not claim mesh acceptance.

## Desktop workflow

Open the existing Engineering Model Studio and choose **3D Geometry Workbench…**. The workbench provides a model tree, central viewport and geometry properties inspector. Click a face, name it as a stable selection, save the model, then reference the selection ID in a boundary condition through Model Studio.

## Canonical data contract

`engineering-model.json` now contains:

- `schema_version: 2` for newly saved projects;
- `named_selections[]` with entity dimension, geometry IDs, semantic subentity labels, selection method and notes;
- `boundaries[].named_selection_ids[]` to link a physical boundary to selected surfaces.

Existing schema v1 projects remain readable. The first save after loading migrates the sidecar to schema v2, adding empty selection arrays as defaults. The workspace document, existing solver cases, simulation runs, meshes and results are not changed by the installer.

## Verification

The Phase 4 unit tests cover schema compatibility, model migration, named-selection reference integrity, primitive tessellation, geometric bounds, Gmsh script generation and the terminal geometry commands. The Qt Geometry Workbench smoke test is optional and is skipped when PySide6 is unavailable in the test environment.
