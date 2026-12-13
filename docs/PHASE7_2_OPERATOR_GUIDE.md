# Phase 7.2 Operator Guide — Ventilation Study

This guide applies to the illustrative project `projects/ventilation-study` described in the development conversation. Check the actual geometry/material values and engineering assumptions in your project before using the commands.

## A. Start with ownership status

```bash
.venv/bin/pex topology --help
.venv/bin/pex topology init projects/ventilation-study \
  --container "Computational envelope" --region "Room air"
.venv/bin/pex topology status projects/ventilation-study
```

`init` creates the topology sidecar if it does not exist. Re-running it without `--overwrite` loads the existing plan. Do not use `--overwrite` casually: it replaces topology assignments in that sidecar.

## B. Classify the server rack

The example represents the rack as a porous fluid region. This is an engineering choice, not an automatic inference. Confirm that a volume-averaged porous model is suitable for the rack and airflow resolution you intend.

```bash
.venv/bin/pex topology assign projects/ventilation-study \
  --geometry "Server rack R01" \
  --role porous \
  --region-name "R01 porous cell zone" \
  --material Air \
  --porous-model darcy_forchheimer
```

This creates a porous region and equipment record. Because no coefficients or IT heat load are supplied above, PEx should report warnings. Do not fill them with guessed values.

Once calibrated data are available, set directional resistance tensors:

```bash
.venv/bin/pex topology porous-set projects/ventilation-study \
  --geometry "Server rack R01" \
  --model darcy_forchheimer \
  --darcy-resistance DX,DY,DZ \
  --forchheimer-resistance FX,FY,FZ
```

Replace `DX,DY,DZ` and `FX,FY,FZ` with reviewed coefficients in the units printed by the command (`1/m²` and `1/m`). Confirm axes relative to the project coordinate system. Set the rack thermal load through the topology assignment/Engineering Model Studio using a measured or design heat load. Record provenance in notes.

## C. Classify the fan

For this example, the cylinder is treated as an actuator fluid zone rather than a solid obstruction:

```bash
.venv/bin/pex topology assign projects/ventilation-study \
  --geometry "Supply fan F01" \
  --role actuator \
  --region-name "Supply fan actuator zone" \
  --material Air
```

This is only a volume classification. It does not create a fan momentum source. Enter a manufacturer fan curve or documented duty point before solver handoff. If the cylinder is only a visual reference, assign `--role reference` instead. If it is intended to be a solid physical object, choose `--role solid` and a reviewed solid material.

## D. Review and validate topology

```bash
.venv/bin/pex topology status projects/ventilation-study
.venv/bin/pex topology validate projects/ventilation-study
```

Resolve all **errors** before exporting. Review warnings, particularly:

- missing Darcy/Forchheimer coefficients;
- missing rack heat load;
- missing fan duty point/curve;
- thermal boundary condition or documented adiabatic assumption;
- unsupported named selections;
- AABB overlaps or child bodies outside the room envelope.

The existing project boundary records should retain the Supply_Inlet, Exhaust_Outlet, Side_Walls, Floor and Ceiling selection IDs. Phase 7.2 validates those references and exports supported semantic faces as physical surface groups.

## E. Prepare mesh controls

```bash
.venv/bin/pex mesh profile-init projects/ventilation-study
.venv/bin/pex mesh profile-show projects/ventilation-study
```

Add a local refinement only after reviewing the actual geometry and mesh scale. Example syntax (values are illustrative):

```bash
.venv/bin/pex mesh refine-add projects/ventilation-study \
  --name "Rack wake" \
  --xmin-m 1.5 --ymin-m 3.0 --zmin-m 0.0 \
  --xmax-m 4.0 --ymax-m 8.0 --zmax-m 3.0 \
  --size-m 0.08 --transition-m 0.5 \
  --reason "Resolve rack wake and recirculation region"
```

The recipe consumes the profile and local refinements. Boundary-layer parameters are still intent-only on the Gmsh 3D tetrahedral route.

## F. Export and parse-check the topology recipe

```bash
.venv/bin/pex topology export projects/ventilation-study
.venv/bin/pex topology check projects/ventilation-study
```

The generated `.geo` file is stored at `geometry/domain-topology.geo`. The check runs the parser/geometry-command stage only; it does not generate a mesh.

If the check fails, inspect:

```bash
cat projects/ventilation-study/reports/domain-topology-report.json
less projects/ventilation-study/geometry/domain-topology.geo
```

Open in the Gmsh GUI for visual inspection:

```bash
gmsh projects/ventilation-study/geometry/domain-topology.geo
```

## G. Generate and inspect a mesh

Only after the topology and mesh profile are reviewed:

```bash
.venv/bin/pex topology mesh projects/ventilation-study
```

This creates `mesh/domain-topology.msh` and `mesh/domain-topology-report.json`. Open it for inspection:

```bash
gmsh projects/ventilation-study/mesh/domain-topology.msh
```

The mesh report lists physical groups and mesh counts. Check region ownership, external patches, internal interfaces, element quality and expected mesh density. The build remains solver-neutral; do not assume Gmsh physical names are already converted into OpenFOAM patches/cellZones.

## H. Where solver generation stands

Phase 7.2 does not generate OpenFOAM dictionaries. After a successful mesh, the next development release must implement and verify a canonical mapping for OpenFOAM Foundation 14 before enabling generated-case execution. Existing-case OpenFOAM run support remains separate.
