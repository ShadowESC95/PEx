# PEx — Physics/Engineering Computer-Aided platform

**Working product name:** PEx (Multiphysics Orchestration, Simulation, Analysis and Integration Core)  
**Status:** engineering project, model, workflow and adapter-integration platform. Numerical solving remains delegated to validated specialist solvers.

## Purpose

Build an integrated, solver-neutral engineering modelling environment around established specialist tools. The platform owns the project/model tree, materials and physics configuration, geometry and mesh lineage, study definitions, solver orchestration, multiphysics data exchange, validation and results presentation. OpenFOAM, Code_Saturne and Elmer remain the numerical engines.

## Design rule

Do not rewrite or copy the existing CFD cases into this repository. Existing cases remain independent, versioned solver assets. In particular, the data-centre v6 case is referenced through `.env.local`; it is not duplicated or modified by this scaffold.

## Core software roles

| Concern | Primary system | Other systems | Platform responsibility |
|---|---|---|---|
| Parametric CAD | FreeCAD | STEP import/export | CAD adapter, units, named domains |
| BIM / building metadata | Bonsai / IFC | Blender | IFC metadata bridge; Blender presentation only |
| Geometry preparation | SALOME | Gmsh | geometry validation and named selections |
| Mesh preparation | SALOME / MED | Gmsh / MSH, CGNS | mesh registry, mapping and quality gates |
| Primary CFD | OpenFOAM Foundation | Code_Saturne | case generation, launch, monitoring, result import |
| Independent CFD | Code_Saturne | OpenFOAM | solver cross-check and validation |
| Solid thermal / FEM | Elmer FEM | future FEM engines | solid-domain solve and field exchange |
| Multiphysics coupling | preCICE where a supported adapter exists | platform-managed data exchange | coupling configuration, mapping, convergence checks |
| Visualisation | ParaView | Blender | scientific plots, reports and presentation assets |

## Important integration boundary

The current preCICE documentation lists an official OpenFOAM adapter and describes partitioned coupling. It does **not** list official Elmer or Code_Saturne adapters in its official-adapter table. Therefore this scaffold treats OpenFOAM/preCICE as the first supported coupling route and treats Elmer and Code_Saturne integration as platform adapters that must initially use staged field exchange or a separately validated custom bridge. Do not assume plug-and-play two-way coupling.

## Install

Requires Python 3.11+ (developed on 3.14). The engineering solvers themselves
(OpenFOAM Foundation, Code_Saturne, Elmer, Gmsh, ParaView, …) are installed
separately; `pex probe` reports which ones PEx can find.

```bash
git clone <this repository> PEx && cd PEx
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[ui,dev]"
cp .env.local.example .env.local   # optional: local solver-case paths
```

## Run

```bash
.venv/bin/pex-gui                   # desktop application (PySide6)
.venv/bin/pex --help                # command-line interface
.venv/bin/pex probe                 # detect installed engineering software
.venv/bin/pex model studio <project-folder>   # open Engineering Model Studio directly
```

Activate the environment (`source .venv/bin/activate`) to use `pex` and
`pex-gui` without the `.venv/bin/` prefix.

Run the tests headless with:

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

## Repository layout

```text
src/pex/        application code (CLI, GUI, model, physics, adapters, workflow)
tests/          automated tests
docs/           architecture, roadmap, operator guides, release notes (docs/releases/), PDF manuals (docs/manuals/)
schemas/        JSON schemas for projects and engineering models
config/         example local configuration and solver profiles
examples/       small reference projects and templates
projects/       your own engineering projects (kept local, not committed)
```

Large engineering data (meshes, solver runs, the 15 GB Data Centre v6 reference
case) is not stored in the repository. See `docs/PROJECT_STRUCTURE.md` for the
full folder contract.

## First milestone

The first usable milestone is a **project manager and solver orchestrator**, not a universal multiphysics solver:

1. Load and validate a platform project manifest.
2. Register an existing OpenFOAM case without changing it.
3. Detect available executables and versions.
4. Run validation and post-processing tasks through explicit adapters.
5. Import fields and metadata into a common results catalogue.
6. Add Elmer and Code_Saturne as independently validated solver backends.
7. Introduce coupling only after field mapping and conservation tests pass.

See `docs/architecture/` and `docs/roadmap/` before implementing solver execution.


## PEx 0.4.0 — staged project review

PEx now exposes one eight-stage design-review engine to both the terminal and desktop interfaces. `pex project review <project>` checks the available evidence at each stage and writes a timestamped-current JSON/Markdown review pair under `reports/design-review/`. The review is non-destructive: it does not rewrite source data, generate a solver deck or launch a solver.

The shared stages are **Define → Model → Physics → Mesh → Solve → Verify → Explore → Deliver**. Core checks include workspace and canonical-model schemas, geometry/material/region/boundary references, physics selection, mesh-control validity, adapter capability and executable screening, disk headroom, run-manifest state and result-file references. Optional discipline plug-ins can add checks to these same stages.

```bash
# Inspect and review a general PEx project
pex project inspect ./my-project
pex project review ./my-project

# Include a managed run in the review and use it as a CI/release gate
pex project review ./my-project --run ./my-project/runs/run-001 --fail-on-warning

# Optional, potentially expensive full-asset hashing
pex project review ./my-project --hash-assets
```

By default, `pex project review` exits 0 when it successfully writes its evidence report, even when the design review is BLOCKED. Use `--fail-on-blocker` to return code 2 when blockers remain, or `--fail-on-warning` to return code 3 when warnings remain. When both gates are supplied, blocker failure (2) takes precedence. Asset hashing is opt-in because native CFD cases, CAD projects and meshes can be several gigabytes. The report always distinguishes a valid project definition from a verified solver mapping; executable detection alone does not authorise solver handoff.

The GUI's **Verify** stage displays the same eight-stage checks and recommended actions, saves the project before review, retains the JSON/Markdown evidence, marks results stale when project data changes, and can open the latest report.

## Example projects are not product boundaries

The Data Centre v6 ventilation case is one reference template. It demonstrates how PEx's common project stages, generic review engine, domain-specific extension, OpenFOAM case adapter, run management, engineering result extraction and reporting fit together. Other example projects and disciplines should contribute their own review plug-ins while using the same PEx project model and workflow. Data Centre is not hard-coded as the primary or required project type.


## Project-first folder organisation

PEx 0.4.1 creates new projects below `projects/<project-name>/` and groups their artefacts by discipline. See `docs/PROJECT_STRUCTURE.md` and `docs/PROJECT_LAYOUT_V2.md`. Release notes are in `docs/releases/`, PDF manuals in `docs/manuals/`, and the physics-guided diffusion research code in `research/physics-guided-diffusion/`. The `pex project audit-tree` command is the required first step before moving the existing mixed root-level research and engineering stores.

## License

PEx is free software, released under the GNU General Public License v3.0 or later (`GPL-3.0-or-later`). See [LICENSE](LICENSE).
