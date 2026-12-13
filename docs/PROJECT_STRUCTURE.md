# PEx repository and engineering-project structure

PEx is the engineering platform. An engineering project is a separate, named workspace underneath `projects/`. New engineering work should not be started in root-level discipline folders such as `CFD/`, `MECH/` or `THERM/`. Those folders currently contain preserved legacy source and research material and remain in place until their project ownership and path references have been audited.

## Repository root

```text
PEx/
├── src/pex/                 # maintained platform application and shared services
├── tests/                   # PEx software tests (not project validation evidence)
├── docs/                    # platform, architecture and operator documentation
├── schemas/                 # versioned project and engineering-model schemas
├── config/                  # local toolchain profiles and examples
├── plugins/                 # optional PEx extensions
├── examples/                # small, read-only reference projects
├── templates/               # reusable blank project templates
├── projects/                # one directory per actual engineering project
├── research/                # research work not yet assigned to a managed project
├── archive/                 # retired code, migration snapshots and patch backups
├── reports/                 # platform-level reports only
├── logs/                    # platform-level logs only
├── pyproject.toml
└── .venv/                   # local development environment (not project data)
```

`research/` holds research work not yet assigned to a managed project. On 2026-12-13 the former top-level `diffusion/`, `THERM/`, `MECH/`, `PF/`, `foam/`, `experiment/`, `validation/`, `research_docs/` and `research_scripts/` stores were identified as one project (the physics-guided diffusion models paper code: its scripts import each other as siblings) and moved together, unchanged, to `research/physics-guided-diffusion/`. Run those scripts from that folder. The top-level `CFD/` directory remains as an empty legacy skeleton referenced by `projects/catalog.json`. When moving other stores, do not move them by folder name alone: first identify project boundaries, source/derived relationships, manifests, scripts, hard-coded paths and result ownership.

## Engineering project root

```text
projects/<project-name>/
├── pex-workspace.json       # PEx workspace identity, brief and settings
├── engineering-model.json   # canonical solver-neutral model when available
├── PROJECT_LAYOUT.md        # explains the folder contract
├── .pex-layout.json         # layout version and selected discipline areas
├── design/                  # shared geometry, topology, materials, loads, boundaries
├── shared/                  # common input data, measurements, assets and references
├── CAD/                     # source, native models, neutral exchanges, drawings, exports
├── BIM/                     # source/federated models, coordination issues and exports
├── CFD/                     # model, mesh, setup, runs, results, visualisation, reports
├── THERM/                   # thermal model, mesh, setup, runs, results, visualisation
├── MECH/                    # mechanical/structural model, mesh, setup, runs and results
├── ELEC/                    # electrical model, mesh, setup, runs and results
├── MULTIPHYSICS/            # coupled model, interfaces, coupling runs and results
├── studies/                 # named scenarios, DOE and design alternatives
├── verification/            # numerical verification evidence
├── validation/              # benchmark and experimental comparison evidence
├── reports/                 # project-level reports and design reviews
└── archive/                 # superseded project artefacts retained as evidence
```

Discipline folders are created according to the selected project template. A general project creates the principal areas; focused templates create only the relevant domain areas and their dependencies. Additional domain folders can be added later with `pex project layout`.

## Where data belongs

| Data | Canonical location |
|---|---|
| Shared engineering geometry and topology | `design/geometry/`, `design/topology/` |
| Native CAD and imported CAD sources | `CAD/native/`, `CAD/source/` |
| IFC/BIM source and federated models | `BIM/source/`, `BIM/federated-models/` |
| Material, load and boundary definitions shared between disciplines | `design/` |
| Solver-specific model and dictionaries | `<DOMAIN>/model/`, `<DOMAIN>/setup/` |
| Meshes and mesh diagnostics | `<DOMAIN>/mesh/` |
| Immutable source cases | source folder under the owning domain or `shared/assets/`; record provenance and read-only state |
| Writable solver working copies and raw solver output | `<DOMAIN>/runs/<adapter>/<run-id>/` |
| Curated engineering quantities and comparisons | `<DOMAIN>/results/` or `studies/<study-id>/` |
| ParaView/other visualisation states and figures | `<DOMAIN>/visualisation/` |
| Numerical verification | `verification/` |
| Experimental/benchmark validation | `validation/` |
| Consolidated deliverables | `reports/` |

Do not store raw simulation time directories in the top-level repository `runs/` folder for new projects. The owning project and discipline should contain their run data. The old root-level `runs/` remains for historical compatibility until migrated.

## Safety and migration policy

1. New projects use `pex project create` or the GUI New Project wizard; both create the same folder structure.
2. Existing projects are not rearranged when opened. `pex project layout <project> --apply` adds missing folders only.
3. `pex project audit-tree <PEx-root>` inventories the full repository and classifies top-level areas without modifying them.
4. No bulk move is performed until a read-only audit identifies ownership and all manifests/path references have a migration plan.
5. Migrations should be transactional: update paths/manifests, verify source hashes, preserve a rollback manifest, and keep source data read-only.
