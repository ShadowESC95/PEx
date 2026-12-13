# PEx Phase 3 — Canonical Engineering Model and Model Studio

## Objective

Phase 3 establishes one typed, solver-neutral engineering model used by the terminal and desktop. It is the contract between the engineering brief, geometry/equipment, physical regions, materials, boundary conditions, physics, meshing, solver intent and verification criteria.

## What is delivered

- Pydantic v2 schema with strict SI-unit field names and discriminated box/cylinder geometry types.
- Equipment records for fans, AHUs, server racks, diffusers, grilles, ducts, heat exchangers, heat sources, pumps, valves and porous inserts.
- Material properties with provenance/source notes.
- Fluid, solid and porous regions with geometry and material references.
- Boundary records linked to regions and geometric entities, including condition, quantity, value/vector, units and profile source.
- Physics selection, turbulence/closure intent, energy equation, gravity, source terms and coupling placeholders.
- Mesh strategy with global settings and local controls.
- Solver intent, time mode, tolerances, linear solver selection and parallel resources.
- Cross-reference and engineering-completeness validation.
- Atomic `engineering-model.json` persistence.
- SVG plan-view schematic and solver-neutral JSON export.
- Shared CLI (`pex model ...`) and a desktop Engineering Model Studio dialog.
- Best-effort import from the original `pex-workspace.json` schema when a sidecar model is first opened.

## Install

From the PEx repository root:

```bash
python /path/to/pie_phase3_engineering_model/install_phase3.py .
```

The installer backs up patched source files to `~/pie-phase3-backup-<timestamp>`. It adds files and integration points; it does not touch OpenFOAM/Elmer/Code_Saturne cases, run directories, meshes or result data. It does not reinstall the editable package.

## Terminal

```bash
pex model init ./my-project --name "Ventilated plant room" --length-m 18 --width-m 12 --height-m 4
pex model show ./my-project
pex model add-box ./my-project --name "AHU plinth" --length-m 2.4 --width-m 1.2 --height-m 1.8 --x-m 1 --y-m 1
pex model add-equipment ./my-project --name "Supply fan" --kind fan --airflow-m3-s 2.4 --pressure-rise-pa 400
pex model add-region ./my-project --name "Supply plenum" --role fluid --material Air
pex model wizard ./my-project
pex model validate ./my-project
pex model preview ./my-project
pex model export ./my-project
```

Use `pex model --help` and `pex model <command> --help` for complete options. The `add-box` command prints the geometry ID; the `add-region` command prints the region ID. Supply those IDs to cross-link entities explicitly.

## Desktop

Open a PEx workspace, navigate to **Model**, and choose **Open Engineering Model Studio** (also available from the Model menu). The studio uses the active workspace directory and creates/opens `engineering-model.json`.

The current viewport is a 2D XY plan schematic for parametric boxes and cylinders. It is not a CAD kernel, not a watertight topology editor and not a mesh display. The geometry tree and property inspector edit the solver-neutral model; project forms remain in the main workflow.

## Validation semantics

- Errors are blocking definition issues, such as dangling references, invalid model relationships or incompatible mandatory configuration.
- Warnings indicate missing engineering evidence or incomplete operating data, such as fan curves, heat loads, material properties, inlets/outlets or geometric selections.
- Information items state known platform limits, notably that a solver-neutral model is not a solver input deck.
- A valid model is not proof of mesh quality, numerical convergence, verification or physical validation.

## Explicitly not delivered yet

- STEP/IGES/BREP import and solid topology healing.
- Full 3D CAD editing, boolean operations, face/edge picking or named CAD selections.
- Gmsh/SALOME mesh generation from this canonical model.
- Automatic OpenFOAM, Elmer or Code_Saturne dictionary generation from the full model.
- Native 3D field visualisation or post-processing.
- Multiphysics coupling execution.

Those are separate adapter and geometry-kernel milestones. The schema provides a stable integration boundary without pretending those systems are already connected.

## Acceptance checks

```bash
.venv/bin/python -m pytest tests/unit -q
.venv/bin/pex model --help
.venv/bin/pex model validate ./my-project
QT_STYLE_OVERRIDE=Fusion .venv/bin/python -m pex.gui.app
```
