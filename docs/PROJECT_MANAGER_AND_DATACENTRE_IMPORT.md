# PEx Project Manager and Data Centre v6 Import

**Patch:** PEx 0.2.0 — Project Manager / Data Centre v6 vertical slice  
**Scope:** project detection, recent projects, GUI entry points and read-only Data Centre v6 model import.

## What this increment adds

### Project discovery

`pex project detect PATH` classifies a selected folder as one of:

- PEx workspace (including legacy `pie-workspace.json` workspaces)
- canonical engineering model without a PEx workspace marker
- Data Centre engineering source with the geometry register and v6 OpenFOAM case
- standalone OpenFOAM case
- CAD source folder
- BIM/IFC source folder
- generic engineering source register
- unclassified directory

The detector inspects known markers and does not modify the selected folder.

### Project Manager CLI

```bash
# Detect a folder
.venv/bin/pex project detect CFD/DATA_CENTRE

# List recent projects and scan a directory for recognised projects
.venv/bin/pex project list --root ~/Desktop/PEx

# Show recent projects
.venv/bin/pex project recent

# Inspect a project/source directory
.venv/bin/pex project inspect projects/data-centre-v6

# Create a normal PEx workspace
.venv/bin/pex project create --name "New study" --destination projects/new-study

# Import Data Centre v6 into a new PEx project
.venv/bin/pex project import-data-centre CFD/DATA_CENTRE \
  --destination projects/data-centre-v6
```

Recent projects are stored per user under `${XDG_CONFIG_HOME:-~/.config}/pex/recent-projects.json`.

### Desktop Project Manager entry points

The Engineering Workspace home page and File menu now provide:

- New project
- Open project
- Open recent
- Detect / import engineering project

Selecting the Data Centre source root runs detection. The user chooses a destination folder and PEx creates the imported workspace there. Selecting an existing PEx workspace opens it directly. Other source types are detected and described; CAD/IFC-specific importers are future work.

### Data Centre v6 importer

The importer reads the authoritative source register and v6 OpenFOAM case and creates a new PEx project. The source CFD case is **not copied, renamed, chmod'ed or modified**. It is registered by a relative path from the new PEx project, and selected source files are SHA-256 hashed into the import manifest.

The importer creates:

- `pex-workspace.json`
- `engineering-model.json`
- `geometry/domain-topology.json`
- `import/import-manifest.json`
- `reports/data-centre-import-report.md`

The canonical model contains:

- one computational room envelope;
- six analytically reconstructed rack boxes;
- one background room-air region;
- six porous rack regions;
- six server-rack equipment records with the heat loads recorded in the source manifest;
- three supply/return patch records from the geometry manifest;
- wall patch records where present in the source mesh boundary file;
- topology child assignments linking geometry, region, equipment and material IDs.

## Coordinate-system transformation

The Data Centre source manifest declares a right-handed source frame:

- source X = room length;
- source Y = vertical;
- source Z = room depth.

The PEx analytic geometry engine uses a Z-up convention. The importer therefore applies the explicit right-handed mapping:

```text
PEx X = source X
PEx Y = source room-depth maximum - source Z
PEx Z = source Y
```

This is a coordinate transform, not an arbitrary dimension reorder. It preserves positive dimensions and right-handedness, makes source vertical +Y map to PEx vertical +Z, and preserves a room origin at (0,0,0) for the supplied case.

For the supplied geometry manifest, the imported model has a 10 x 5 x 3 m PEx envelope and six 0.8 x 1.0 x 2.4 m rack boxes (1.92 m³ each). Source and transformed bounds are retained in `import/import-manifest.json`.

## Engineering information and limits

The importer reads the thermophysical values from `constant/physicalProperties`. Thermal conductivity is recorded as a derived value using `k = mu * Cp / Pr`, and the derivation is declared in the material provenance. The source equation of state and Boussinesq coefficient are recorded.

The importer does **not** invent or infer:

- Darcy resistance tensors;
- Forchheimer resistance tensors;
- fan curves, fan pressure rise or fan hardware geometry;
- native CAD/B-rep solids;
- CAD-kernel persistent face IDs;
- unprovided gravity dictionary values or solver-specific options.

The six rack boxes are explicitly marked as **derived analytic geometry from the v6 manifest / OpenFOAM cell-zone bounds**, not imported CAD. Boundary patch extents are retained as metadata; a patch record referring to the envelope is not claimed to be a persistent CAD face selection.

The topology plan is created, and topology validation is run. With the supplied source case, geometry/topology checks can complete without errors, but warnings remain for missing porous resistance tensors and other unresolved physical inputs. **No Boolean fragmentation, new mesh, solver case generation or solver execution is performed by import. Solver handoff remains blocked pending engineering review.**

## Applying the patch

1. Extract the patch ZIP to a temporary folder, for example `~/Desktop/PEx_Project_Manager_Import_Patch`.
2. Review this document and the included file list.
3. Run the included patch installer in dry-run mode:

   ```bash
   python3 apply_pex_patch.py --target ~/Desktop/PEx --dry-run
   ```

4. Apply after confirming the target is `~/Desktop/PEx`:

   ```bash
   python3 apply_pex_patch.py --target ~/Desktop/PEx --apply
   ```

5. Run acceptance checks:

   ```bash
   cd ~/Desktop/PEx
   .venv/bin/python -m pytest -q
   .venv/bin/pex project --help
   .venv/bin/pex project detect CFD/DATA_CENTRE
   ```

6. Import the Data Centre project:

   ```bash
   .venv/bin/pex project import-data-centre CFD/DATA_CENTRE \
     --destination projects/data-centre-v6
   ```

   The destination must be new or empty. The importer refuses a non-empty destination.

7. Launch the desktop and use **Detect / import engineering project…** or open the created workspace:

   ```bash
   QT_STYLE_OVERRIDE=Fusion .venv/bin/python -m pex.gui
   ```

## Acceptance status from the development bundle

The patch was tested against the supplied 253-file PEx development bundle:

- Previous bundled suite: 106 passed, 8 skipped.
- Patched suite: **114 passed, 8 skipped**.
- Project detector CLI smoke test: passed.
- Data Centre v6 import against the bundled source: passed.
- Imported source-case files: not modified.
- Imported model: 7 geometry bodies, 6 equipment records, 7 physical regions, 7 boundary records, 6 topology assignments.
- Imported topology validation: 0 errors; warnings retained for unresolved engineering properties and selections.

PySide6 is not installed in the patch-build environment, so GUI runtime automation was not available here. The GUI changes pass Python compilation but still require a workstation GUI launch check after patch installation.

## Next implementation gates

This increment is the Project Manager / Engineering Import foundation, not the complete end-to-end simulation promise. The following gates remain:

1. CAD and BIM/IFC importers with source-unit prompts, hashes and persistent semantic identity.
2. Interactive 3D geometry / assembly editing and robust CAD topology resolution.
3. A managed initial-run copy workflow (the current OpenFOAM run manager primarily supports restart preparation).
4. Mesh preflight, `checkMesh` report capture, physical-zone and boundary mapping checks.
5. Version-specific OpenFOAM Foundation 14 capability and input mapping, including porous resistance and thermal source review.
6. Managed solver run, monitoring, cancellation, restart and result collection.
7. Project-aware VTK/ParaView results views, plots, rack QoIs and evidence-backed reports.
8. The same project operations exposed through the GUI and CLI, with no separate project data models.
