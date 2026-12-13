# PEx repository and engineering-project structure

PEx is the engineering platform. An engineering project is a separate, named workspace underneath `projects/`. Keep engineering work inside its project rather than in discipline folders at the repository root.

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
├── reports/                 # platform-level reports only
├── logs/                    # platform-level logs only
├── pyproject.toml
└── .venv/                   # local development environment (not project data)
```

`projects/`, `reports/`, `logs/`, `runs/` and `workspaces/` hold local data. They are listed in `.gitignore` and are not committed.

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

## Safety policy

1. New projects use `pex project create` or the GUI New Project wizard; both create the same folder structure.
2. Existing projects are not rearranged when opened. `pex project layout <project> --apply` adds missing folders only.
3. `pex project review` writes its reports to `<project>/reports/design-review/` by default. Use `--report-dir <directory>` to write them outside the project, or `--no-write-report` to run the checks without writing files.
