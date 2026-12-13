# PEx Phase 7.2 Release Notes

## Added

- `DomainTopologyPlan` sidecar at `geometry/domain-topology.json`.
- Explicit child-body dispositions: `porous`, `actuator`, `solid`, and `reference`.
- Linked physical regions and equipment metadata for porous racks, fan/actuator zones and solid bodies.
- Synchronisation of porous and actuator declarations into the existing Physics Workbench sidecar; solid assignments promote an enabled heat-transfer instance to conjugate heat transfer and include both fluid and solid region IDs.
- Parent/child containment and child/child AABB-overlap preflight checks.
- Gmsh OpenCASCADE `BooleanFragments` recipe generation for parametric analytic geometry.
- Separate physical volume groups for background free fluid, porous cell zones, actuator cell zones and solid regions.
- Supported solid-fluid interface surface groups for axis-aligned box faces and planar cylinder caps.
- Named surface-group export after fragmentation for supported semantic selections.
- Translation of saved global mesh controls and local refinement boxes into Gmsh fields/options.
- Read-only Gmsh parse check, 3D MSH4 build and mesh consistency report.
- CLI command group `pex topology` and a Physical Domains & Topology dialog in Engineering Model Studio.

## Behavioural safeguards

- Unassigned non-container geometry blocks topology export.
- Child bodies outside the container or overlapping another child AABB block topology export.
- Missing porous coefficients, rack heat load and fan duty are warnings, not fabricated defaults.
- Unsupported rotated/curved named faces are noted and not silently mapped.
- Solver handoff remains false even after a mesh is generated.
- The mesh build always regenerates the topology recipe from the current project records, avoiding accidental use of stale geometry output.

## Not included

- STEP/IGES/BREP persistent CAD topology mapping into the Boolean domain engine.
- Interactive Boolean tag-selection editor for arbitrary CAD assemblies.
- Non-axis-aligned analytic named face selection persistence.
- Actual 3D prism boundary-layer generation in the Gmsh tetrahedral route.
- Canonical solver input generation or solver execution.
- Physical validation or mesh-independence certification.

## Tests

Bundle unit tests exercise classification, region/equipment reuse, missing assignments, containment, overlap, solid interfaces, local mesh-field translation, named boundary groups and CLI commands. Qt construction smoke test is optional and is skipped when PySide6 is unavailable in the test environment. Gmsh execution must be verified on a machine with the target Gmsh build.
