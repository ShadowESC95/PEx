# PEx Phase 4.1 and Phase 5 - CAD and Meshing Foundation

## Scope

This package extends the Phase 4 parametric geometry workbench with a project-local CAD import register, OpenCASCADE Boolean recipe generation, a reusable Gmsh mesh profile, local refinement boxes, 3D mesh generation and a first mesh consistency inspection path.

It is an additive upgrade. It does not rewrite `engineering-model.json`, the original CAD file, a solver case, a previous mesh or a simulation run.

## Phase 4.1 capabilities in this release

- Import STEP (`.step`, `.stp`), IGES (`.iges`, `.igs`) and BREP (`.brep`) through the installed Gmsh executable and OpenCASCADE.
- Copy the source CAD into `geometry/imports/` and record its SHA-256 digest, original location, explicit scale factor to metres, assembly label, imported BREP, import script and timestamp in `geometry/cad-manifest.json`.
- Use an explicit `--scale-to-m` factor. For source geometry expressed in millimetres, use `0.001`; PEx does not infer ambiguous units.
- Create explicit Boolean union, difference, intersection and fragment scripts. The user must verify Gmsh elementary volume tags after all selected assets are merged.
- Launch imported BREP assets in the Gmsh GUI for topology inspection.

### CAD topology and assembly limitations

The `assembly` field currently groups imported files in the manifest. It is not yet a full editable assembly graph with constraint mates, component transformations, suppression states or persisted CAD references to individual faces and edges.

Boolean scripts are reproducible recipes, not an automatic, hidden operation. Volume tags must be verified in Gmsh after merging the selected assets. PEx does not yet expose a robust CAD B-rep topology fingerprint or guarantee that raw face numbers survive CAD healing, Boolean operations or re-import. Therefore, a face tag must not be used as a permanent boundary-condition identity.

The CAD import process creates a project-local BREP copy through Gmsh. Inspect imported solids, shells, gaps, orientation, scale and healing effects before treating the model as usable engineering geometry. The original source file remains preserved in `geometry/imports/`.

## Phase 5 capabilities in this release

- A project-scoped `mesh/mesh-profile.json` separate from solver-specific settings.
- Global/minimum mesh size, curvature sizing, 2D and 3D Gmsh algorithm selections, optimization switches and MSH 4.1 ASCII output.
- Axis-aligned local `Box` refinement fields from explicit bounds.
- Conversion of existing PEx `LocalMeshControl` targets into local Gmsh refinement boxes when their geometry references can be bounded from supported parametric primitives.
- 3D Gmsh volume mesh generation from the parametric geometry export or an imported BREP asset.
- Gmsh `-check` consistency inspection and a JSON report containing mesh file size, format version, node/element counts, logs and quality-metric coverage.

## Boundary-layer truth in 3D

The current Gmsh `BoundaryLayer` size-field implementation is documented as 2D-only. This Phase 5 Gmsh backend therefore does not claim to generate 3D prism boundary layers. It records the requested layer count, first-layer height, growth ratio and target y-plus as engineering intent, and reports that the layers were not generated.

For 3D CFD wall layers, the next mesher adapter should target a 3D-capable method such as OpenFOAM `snappyHexMesh` layer addition, SALOME/SMESH workflows or another validated 3D layer-capable backend. A backend must prove the resulting layer count, thickness progression, prism/hex topology, wall-normal direction and coverage before PEx marks the requirement as met.

## Terminal workflow

```bash
# Import a STEP assembly; if source units are millimetres, scale to metres.
pex cad import PROJECT ./building.step --name Building --assembly Building --scale-to-m 0.001

# List imported assets and inspect an asset in Gmsh.
pex cad list PROJECT
pex cad open PROJECT Building

# Prepare a Boolean recipe. Verify volume tags in Gmsh before --execute.
pex cad boolean-script PROJECT \
  --assets Building,PlantRoom \
  --operation fragment \
  --objects 1,2 --tools 3 \
  --name building_fragmentation

# Initialise and inspect mesh controls.
pex mesh profile-init PROJECT
pex mesh profile-show PROJECT

# Add local refinement around an equipment wake (all coordinates in metres).
pex mesh refine-add PROJECT --name FanWake \
  --xmin-m 4 --ymin-m 2 --zmin-m 0.5 \
  --xmax-m 8 --ymax-m 6 --zmax-m 3 \
  --size-m 0.05 --transition-m 0.5 \
  --reason "Resolve fan discharge and near-field gradients"

# Record wall-layer intent; this does not create 3D prism layers.
pex mesh layer-intent PROJECT --count 10 --first-height-m 0.0008 --growth 1.2 --target-y-plus 1

# Build and inspect. Use --source cad --cad-asset Building for imported CAD.
pex mesh build PROJECT --source cad --cad-asset Building
pex mesh inspect PROJECT PROJECT/mesh/model.msh
```

In the final inspect command, substitute the actual project path for both arguments; `mesh_file` may also be an absolute path.

## Desktop workflow

Open the Engineering Model Studio and choose **CAD & Meshing Workbench**. Import a CAD file, set the source unit conversion explicitly, assign an assembly label, select the source, set global/minimum sizing, add refinement boxes, save the profile, generate a mesh and inspect the Gmsh consistency log.

The workbench is a front-end to the same project-local CAD manifest and mesh profile used by the terminal. It does not maintain a separate GUI-only model.

## Output layout

```text
PROJECT/
  engineering-model.json
  geometry/
    cad-manifest.json
    imports/
      <asset>_<id>.step
      <asset>_<id>.brep
      <asset>_<id>_import.geo
    operations/
      <boolean-recipe>.geo
      <boolean-result>.brep          # only after explicit execution
  mesh/
    mesh-profile.json
    mesh-build.geo
    model.msh
    mesh-report.json
    mesh-inspection.json
```

## Quality and solver handoff

A successful Gmsh `-check` means the mesh passed the consistency checks that Gmsh performs. It is not a mesh-independent-study result, it is not a solver-specific quality acceptance, and it does not certify physical validity.

The current report leaves skewness, non-orthogonality, scaled Jacobian distribution and aspect-ratio distribution as `not_evaluated`. For OpenFOAM, use the relevant `checkMesh` workflow on the converted solver mesh. For Code_Saturne and Elmer, use their respective mesh/preprocessor checks and validate units, physical groups, orientation, supported element types and boundary mapping. No solver handoff is marked ready until physical regions/patches and adapter mapping have been reviewed.

## Installation and rollback

```bash
cd ~/Downloads
unzip pie_phase41_5.zip
cd ~/Desktop/physics-guidance-main/PEx
python ~/Downloads/pie_phase41_5/install_phase41_5.py .
.venv/bin/python -m pytest tests/unit -q
```

The installer creates a timestamped backup beside the repository. It changes source modules, a CLI registration module, the Model Studio entry point, tests and docs only. To roll back, restore the changed files from the printed backup directory.

Gmsh must be available on `PATH` or supplied using `--gmsh /path/to/gmsh`. The package does not automatically install a CAD kernel.
