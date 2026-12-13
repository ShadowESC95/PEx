# Phase 7.2 — Physical-Domain Ownership and Conformal Topology

## 1. Purpose

Phase 7.2 closes the gap between a list of engineering geometry objects and a meshable multi-region topology plan. It answers a critical question before meshing: **what physical domain does each geometric body represent?**

The new plan is stored in:

```text
PROJECT/geometry/domain-topology.json
```

It is deliberately separate from `engineering-model.json`. The engineering model remains the canonical record of project geometry, equipment, materials, physical regions, named selections and boundary conditions. The topology plan records how child geometry is owned by a background container and how those roles should be assembled for meshing.

## 2. Domain roles

| Role | Model interpretation | Gmsh treatment |
|---|---|---|
| `porous` | Fluid-filled porous subregion, e.g. a server rack represented by volume-averaged resistance | Separate physical volume / intended cell zone |
| `actuator` | Fluid subregion in which a fan or actuator model will later act | Separate physical volume / intended cell zone |
| `solid` | Actual solid material region for conduction or conjugate heat transfer | Separate physical volume and supported solid-fluid interface surface groups |
| `reference` | Geometry retained for context but excluded from the computational topology build | Omitted from the active BooleanFragments geometry |

The enclosing geometry is the background computational envelope and is linked to a fluid region. Its remaining volume after child domains are removed becomes the free-fluid region.

### Porous racks

A porous assignment creates a `RegionRole.POROUS` region with the selected fluid-compatible material. It can record a Darcy or Darcy–Forchheimer formulation and directional coefficients. The equipment record can also store the rack's thermal load. The values must come from the actual rack pressure-drop/permeability data and heat dissipation; the package does not infer them from dimensions or copy values from an unrelated example.

### Fan / actuator zones

An actuator assignment creates a fluid region and equipment record for the fan. The geometry is a computational actuation volume, not automatically a resolved rotating blade model. A manufacturer curve or measured operating point is required before a solver-specific fan source can be mapped.

### Solid bodies

A solid assignment requires a solid material and solid physical region. The current topology exporter can create selected internal interface groups for axis-aligned box faces and planar cylinder caps. Curved lateral cylinder faces and rotated solid faces are explicitly reported as unsupported by this semantic-face path.

### Reference geometry

Reference geometry is omitted from the active Boolean operation. It cannot already own an active physical region or equipment record; resolve those records deliberately before switching it to reference-only.

## 3. Topology preflight

Before export, PEx checks:

- The topology plan still references the current engineering model.
- The background container and fluid region exist and are compatible.
- Every non-container geometry body has exactly one disposition.
- Physical region, material and equipment references exist.
- Porous resistance tensors are finite and non-negative; at least one Darcy component must be positive.
- Actuator zones are fluid regions; a fan curve or operating point is flagged if absent.
- Child geometry lies inside the parent container.
- Child AABBs do not overlap one another.
- Boundary named-selection IDs exist and reference surface selections.
- Missing inlet, outlet and thermal boundary registrations are surfaced as findings.

AABB overlap is conservative: two curved or rotated bodies can have overlapping bounding boxes without their exact geometry intersecting. Phase 7.2 blocks such cases to avoid silently misassigning a fragment. Resolve them explicitly in CAD or through a later topology-aware exact classification workflow.

## 4. Boolean-fragment construction

For the current parametric primitive route, the Gmsh script:

1. Recreates the active box/cylinder primitives using the canonical geometry exporter.
2. Applies OpenCASCADE `BooleanFragments` between the enclosing volume and all active child domains.
3. Queries each child's resulting volumes using an expanded bounding box.
4. Creates the background free-fluid volume by subtracting all child volume arrays from the complete post-fragment volume list.
5. Assigns physical volume groups to free-fluid, porous, actuator and solid domains.
6. Creates supported named physical surface groups after fragmentation.
7. Adds supported solid-fluid interface surface groups.
8. Appends global and local mesh controls from the saved PEx mesh profile.

Volume groups use labels that preserve engineering role:

- `<background-region> / free-fluid`
- `PEx CellZone / Porous / <region>`
- `PEx CellZone / Actuator / <region>`
- `<solid-region>`

Porous and actuator transition faces are internal cell-zone interfaces, not external boundary patches. Solid-fluid interfaces are emitted separately where the analytic face path can identify them.

## 5. Named selections

The existing selection IDs are preserved. For supported axis-aligned parametric faces, the exporter resolves semantic labels such as `x_min`, `y_max`, and `z_min` against the post-fragment geometry using surface bounding boxes.

Supported in this phase:

- Axis-aligned faces of parametric boxes.
- Planar caps of unrotated parametric cylinders.

Not yet resolved:

- Imported CAD face identity across topology changes.
- Rotated analytic faces.
- Curved cylinder lateral surfaces.
- Arbitrary spline/NURBS CAD faces.

Unsupported selections are written as explanatory comments in the `.geo` recipe and are not represented as solver-ready patches.

## 6. Mesh controls

Phase 7.2 reads the mesh profile and local refinement records and emits Gmsh global size/algorithm/optimisation options and `Box` background mesh fields. Local controls are preserved as named engineering refinements.

The present 3D route creates a tetrahedral mesh. It does **not** create prism/inflation layers. Requested first-layer height, growth rate, number of layers and y-plus target remain recorded as design intent. A later 3D-capable meshing path (for example snappyHexMesh or a verified prism-layer mesher) must implement and inspect wall layers.

## 7. Mesh and solver gates

`pex topology check` regenerates the recipe and runs Gmsh `-parse_and_exit`. It does not mesh.

`pex topology mesh` regenerates the current recipe, repeats the parse check, runs Gmsh 3D MSH4 generation, extracts mesh counts/physical names and calls the existing mesh consistency checker.

Even a passing mesh check does not establish:

- physical correctness of the CAD model;
- quality suitability for a particular turbulence/thermal model;
- boundary-layer adequacy or y-plus suitability;
- mesh independence;
- correct solver import of physical names;
- convergence or conservation;
- physical validation against measurements or benchmarks.

`solver_handoff_ready` remains false. Canonical OpenFOAM/Elmer/Code_Saturne mappings are separate adapter release gates.

## 8. Current geometry scope

The Phase 7.2 Boolean exporter operates on the canonical parametric box and cylinder records. Phase 4.1 can import STEP/IGES/BREP files into project assets, but stable CAD topology identity and named-face mapping from those imported BREP assets are not yet connected to this domain-topology exporter. Do not assume that an imported CAD file is automatically included in the Phase 7.2 Boolean recipe.

## 9. Project safety

The installer does not touch user projects. Topology commands write only under the named project:

```text
geometry/domain-topology.json
geometry/domain-topology.geo
geometry/_pie_topology_primitives.geo
reports/domain-topology-report.json
reports/domain-topology-readiness.json
mesh/domain-topology.msh
mesh/domain-topology-report.json
```

Existing source CFD cases and previous run directories are not modified by the installer or these project-local topology operations.
