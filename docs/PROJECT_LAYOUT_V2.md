# PEx project layout v2

This layout applies to an individual engineering project, not to the PEx software repository. It makes the project name the first organisational level and the disciplines the next level.

## Create

```bash
.venv/bin/pex project create \
  --name "Example engineering project" \
  --destination projects/example-engineering-project \
  --template general
```

Profiles include `general`, `cad`, `cfd`, `thermal`, `mechanical`, `electrical`, `electromagnetics`, `process`, `acoustics` and `multiphysics`. The GUI New Project wizard offers the same profiles.


## Example project tree

A general project can grow into the following structure. The tree is illustrative; a focused template creates only its selected disciplines, and new disciplines can be added later.

```text
projects/central-plant-upgrade/
├── pex-workspace.json
├── engineering-model.json
├── .pex-layout.json
├── design/
│   ├── geometry/
│   ├── topology/
│   ├── materials/
│   ├── loads/
│   └── boundary-conditions/
├── shared/
│   ├── assets/
│   ├── input-data/
│   ├── measured-data/
│   └── reference/
├── CAD/
│   ├── source/
│   ├── native/
│   ├── exchange/
│   ├── drawings/
│   └── exports/
├── BIM/
│   ├── source/
│   ├── federated-models/
│   ├── coordination/
│   ├── issues/
│   └── exports/
├── CFD/
│   ├── model/
│   ├── mesh/
│   ├── setup/
│   ├── runs/<adapter>/<run-id>/
│   ├── results/
│   ├── visualisation/
│   └── reports/
├── THERM/
│   ├── model/
│   ├── mesh/
│   ├── setup/
│   ├── runs/<adapter>/<run-id>/
│   ├── results/
│   ├── visualisation/
│   └── reports/
├── MECH/ ...
├── ELEC/ ...
├── MULTIPHYSICS/ ...
├── studies/<study-id>/
├── verification/
├── validation/
├── reports/
└── archive/
```

The key separation is deliberate: shared project intent and inputs live once at the project root; each discipline owns its solver-specific model, mesh, setup, run data, results and visualisation; studies compare named alternatives; verification and validation retain evidence across the project; consolidated deliverables are stored in the project-level `reports/`.

## Inspect and extend

```bash
.venv/bin/pex project tree projects/example-engineering-project --depth 4
.venv/bin/pex project layout projects/example-engineering-project --template cfd
.venv/bin/pex project layout projects/example-engineering-project --template cfd --apply
```

`layout` is a preview unless `--apply` is passed. Applying a layout is additive: it creates missing directories and updates `.pex-layout.json`; it does not move, rename, delete or overwrite project files.
