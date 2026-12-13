# PEx Data Centre v6 — end-to-end engineering workflow

**Workflow patch:** 0.3.1 (readiness and gravity corrections)

**Workflow status:** implemented as a managed existing-case vertical slice; execution remains conditional on the installed source case passing local mesh and solver preflight.  
**Scope:** project import, engineering model, topology references, isolated OpenFOAM execution, result extraction, ParaView rendering and evidence-backed reporting.  
**Important boundary:** PEx currently runs the registered OpenFOAM case from an isolated copy. It does not yet generate an equivalent OpenFOAM solver deck from the canonical PEx engineering model.

## 1. What this workflow does

The workflow connects the Data Centre v6 project to the existing PEx project, model, physical-region, topology, run-management and reporting services:

1. Import the Data Centre source project and record source file hashes.
2. Reconstruct the 10 m × 3 m × 5 m room envelope and six rack volumes from the authoritative v6 geometry manifest and cell-zone definitions.
3. Preserve source coordinate-frame information, source patch names, cell-zone identifiers, engineering records and source references.
4. Prepare an isolated run directory containing copies of `system/`, `constant/` and `0/`; the registered source case is never edited by PEx.
5. Audit the existing mesh, rack cell zones and boundary patches, then run `checkMesh -allTopology -allGeometry`.
6. Validate the OpenFOAM command, initial fields, boundary-field coverage, gravity, rack physics sources and solver executable.
7. Execute `foamRun -solver fluid` with live status, log capture, timeout and graceful cancellation.
8. Extract residual, continuity, Courant and rack-zone volume-average information from the supported function-object outputs.
9. Use `pvpython` to render temperature, `p_rgh`, velocity magnitude and a mid-height temperature slice; write a ParaView state where supported.
10. Generate JSON, Markdown and HTML engineering reports with provenance, findings, run status, result tables and visualisation artifacts.

The 10 × 3 × 5 m room, six 1.92 m³ rack zones, 1,000 W/rack source-register values and named inlet/return patches are imported as source-derived information. The rack STL files retained from v4/v5 are historical references and must not be used to replace missing v6 CAD surfaces.

## 2. Install the workflow patch

Extract the PEx Data Centre workflow patch, then from the extracted directory run:

```bash
python3 apply_pex_workflow_patch.py --target ~/Desktop/PEx --dry-run
python3 apply_pex_workflow_patch.py --target ~/Desktop/PEx --apply
```

The dry run does not write files. The apply operation creates per-file backups beneath:

```text
~/Desktop/PEx/archive/patch-backups/
```

Then update the editable package metadata and run tests:

```bash
cd ~/Desktop/PEx
.venv/bin/python -m pip install -e ".[ui,dev]"
.venv/bin/python -m pytest -q
.venv/bin/pex datacentre --help
```

## 3. Import the Data Centre source

If the PEx project has not already been imported:

```bash
.venv/bin/pex project import-data-centre \
  CFD/DATA_CENTRE \
  --destination projects/data-centre-v6
```

If `projects/data-centre-v6/import/import-manifest.json` already exists, do not import over it. Inspect the project instead:

```bash
.venv/bin/pex project inspect projects/data-centre-v6
.venv/bin/pex datacentre source projects/data-centre-v6
```

The import produces derived analytic box geometry from the manifest and cell-zone bounds. These boxes are not native CAD B-reps. The import manifest stores the source case reference, mapping records and source SHA-256 hashes. Source CAD, original OpenFOAM dictionaries, meshes and original results remain reference assets.

## 4. Run readiness and physics gates

The workflow intentionally blocks a full engineering run unless these conditions are met:

- A complete `constant/polyMesh` exists: `points`, `faces`, `owner`, `neighbour` and `boundary`.
- The six `rack1`…`rack6` cell zones can be decoded, contain valid non-overlapping cell labels and are present in the case.
- Required patches `coldAisleSupply`, `hotReturnA` and `hotReturnB` are present and have faces.
- `checkMesh` reports `Mesh OK` after the requested full topology/geometry checks.
- Required fields `U`, `T`, `p` and `p_rgh` exist and include the required inlet/return patch definitions.
- The native solver contract is OpenFOAM Foundation `foamRun` with the `fluid` module and an executable is available.
- If the case uses Boussinesq/`p_rgh`, a valid `constant/g` exists. If it does not, the engineer must confirm the gravity vector in the source OpenFOAM frame. An explicit PEx gravity confirmation takes precedence over any source-case gravity field and writes `constant/g` only in the isolated run copy. When no override is supplied, the source-case field is retained and validated. PEx accepts both OpenFOAM `uniformDimensionedVectorField` value styles: `value (x y z);` and `value uniform (x y z);`.
- Active porous-resistance and rack heat-source models must be present in the active case dictionaries for a design-grade run.

### Why the rack physics gate exists

The geometry manifest records 1,000 W per rack and the model contains six porous zones, but metadata is not the same as an active OpenFOAM source term. PEx checks the active `fvModels`, `fvOptions` and supported porosity dictionaries for porous-resistance and heat-source declarations. It does not infer a Darcy/Forchheimer tensor from a post-processing script, and it does not inject heat based only on the register value.

The `calculate_v6_cellwise_darcy.py` analysis uses assumed resistance coefficients to calculate a post-processing quantity. That script is not itself an active momentum source model. The coefficients must be reviewed and implemented in a solver-native model before the run can be described as a calibrated porous-rack simulation.

### Diagnostic baseline mode

A diagnostic baseline can be run only by explicitly opting in:

```bash
.venv/bin/pex datacentre pipeline projects/data-centre-v6 \
  --gravity-vector "0 -9.81 0" \
  --allow-unmodelled-rack-physics \
  --end-time 8
```

Use the gravity vector only after confirming that the source OpenFOAM frame has +Y upward. The supplied source register declares Y vertical. The command above is therefore an engineer confirmation, not an automatic assumption by PEx.

The override permits reproduction of the native case as configured without active rack resistance and rack heat source models. Reports label it **DIAGNOSTIC BASELINE**. It is not a calibrated rack-performance prediction and must not be used to make design claims about 1 kW/rack operation or porous pressure loss.

For an engineering-candidate run, first add and review the correct solver-native gravity, porous resistance and heat-source dictionaries. Then import/review the updated source and rerun preflight without `--allow-unmodelled-rack-physics`.

## 5. Run commands individually

Prepare an isolated working copy:

```bash
.venv/bin/pex datacentre prepare projects/data-centre-v6 \
  --end-time 8 \
  --gravity-vector "0 -9.81 0"
```

For a diagnostic baseline, add `--allow-unmodelled-rack-physics`.

List the new run directory printed by the command, then audit it:

```bash
.venv/bin/pex datacentre mesh-audit \
  projects/data-centre-v6 \
  projects/data-centre-v6/runs/openfoam/<RUN_ID>
```

Review solver mapping and preflight:

```bash
.venv/bin/pex datacentre solver-preflight \
  projects/data-centre-v6 \
  projects/data-centre-v6/runs/openfoam/<RUN_ID>
```

Run only after both audit and preflight pass:

```bash
.venv/bin/pex datacentre run \
  projects/data-centre-v6 \
  projects/data-centre-v6/runs/openfoam/<RUN_ID> \
  --timeout 7200
```

Inspect progress and results:

```bash
.venv/bin/pex datacentre status projects/data-centre-v6 projects/data-centre-v6/runs/openfoam/<RUN_ID>
.venv/bin/pex datacentre results projects/data-centre-v6 projects/data-centre-v6/runs/openfoam/<RUN_ID>
```

Render/open the results and generate the report:

```bash
.venv/bin/pex datacentre visualise projects/data-centre-v6 projects/data-centre-v6/runs/openfoam/<RUN_ID>
.venv/bin/pex datacentre report projects/data-centre-v6 projects/data-centre-v6/runs/openfoam/<RUN_ID>
```

Or use the one-command workflow:

```bash
.venv/bin/pex datacentre pipeline projects/data-centre-v6 \
  --gravity-vector "0 -9.81 0" \
  --end-time 8 \
  --render-visualisation \
  --open-visualisation
```

Append `--allow-unmodelled-rack-physics` only for an explicitly accepted diagnostic baseline. The GUI exposes the equivalent confirmation and runs the same CLI service in a child process; it does not implement a separate solver path.

## 6. Mesh regeneration boundary

The supplied v6 `snappyHexMeshDict` references `rack1.stl` through `rack6.stl`, but the inventory bundle does not contain those files under `constant/triSurface`. The historical v4/v5 rack STL files are documented as dimensionally incompatible with the v6 arrangement. PEx therefore does not rebuild this mesh from those historical files.

The current vertical slice audits and reuses the existing v6 `polyMesh`. Before enabling mesh regeneration, provide the authoritative v6 source surfaces or an equivalent reviewed geometry source, confirm units/orientation and rerun CAD-to-mesh acceptance tests. A `checkMesh` pass on an existing mesh is mesh-consistency evidence, not grid independence or physical validation.

## 7. Run artifacts

Each PEx run is stored beneath:

```text
projects/data-centre-v6/runs/openfoam/<RUN_ID>/
```

Typical files include:

- `run.json`, `status.json` — run identity, source hashes, state and progress.
- `mesh-audit.json`, `logs/checkMesh.log` — mesh/zone/patch audit.
- `solver-preflight.json` — native mapping, physics readiness and blockers/warnings.
- `logs/foamRun.log` — complete solver output.
- `results.json`, `residuals.csv`, `residuals.svg` — convergence/continuity data when available.
- `engineering_results.json`, `rack_metrics.csv` — rack cell-zone volume averages when the function-object output exists.
- `visualisation/` — pvpython rendering script/log, PNG snapshots and `.pvsm` state where rendering succeeds.

Reports are written to:

```text
projects/data-centre-v6/reports/datacentre/<RUN_ID>/
```

They include `index.html`, `report.md`, `report.json` and the rack-temperature SVG when data is available. The HTML report links back to the corresponding run artifacts.

## 8. Result interpretation limits

- Rack temperatures are volume averages over porous cell-zone cells; they are not rack inlet temperatures.
- Velocity magnitude is calculated from the volume-average velocity vector; it is not rack through-flow or inlet velocity.
- The imported supply/return patch definitions do not identify a physical fan, AHU or fan curve.
- The manifest's heat-source values are not applied unless active solver source terms are configured.
- A solver return code of zero and an `End` marker are execution evidence, not proof of convergence, mesh independence or physical validity.
- ParaView screenshots are visualisation artifacts, not verification results.
- A report marked `completed_diagnostic_baseline`, `execution_finished_unverified`, `completed_with_engineering_evidence_gaps` or `completed_with_visualisation_gaps` must not be interpreted as a fully verified engineering outcome.

## 9. Desktop workflow

Open PEx:

```bash
QT_STYLE_OVERRIDE=Fusion .venv/bin/python -m pex.gui
```

Open or import the Data Centre v6 project using File → Detect / import engineering project. On the Engineering Workspace page, choose **Open Data Centre workflow**. The workflow dialog supports:

- target run time;
- explicit gravity confirmation;
- explicit diagnostic-baseline authorisation;
- optional pvpython screenshot rendering;
- optional ParaView launch;
- live progress/status and appended solver log output;
- graceful cancellation;
- opening the latest HTML engineering report.

## 10. Acceptance criteria for the Data Centre vertical slice

A design-grade PEx Data Centre demonstration is accepted only when:

1. Source files remain unchanged and match the registered source hashes.
2. The imported room/rack geometry and source coordinate transform are reviewed.
3. All six cell zones decode and match the source geometry/region identities.
4. The three supply/return patches are mapped in the relevant fields.
5. Mesh audit and full `checkMesh` pass; quality metrics are reviewed against project-specific criteria.
6. Gravity, porous-resistance and rack heat-source models are explicit, solver-version compatible and reviewed.
7. `foamRun -solver fluid` completes in the isolated run directory with expected termination.
8. Residuals, Courant/time-step behaviour, mass/energy balances and six rack metrics are reviewed.
9. ParaView outputs are reproducible from the pinned run and use stated field units/time.
10. HTML/Markdown/JSON reports contain the source/model/run/mesh/solver provenance, limitations and evidence links.

The same services are intended to be reused by future CAD, BIM/IFC, FEA, thermal and coupled multiphysics workflows. This Data Centre implementation is one CFD vertical slice, not the product boundary of PEx.


## 11. Patch 0.3.1 corrections

- An explicit gravity vector is written to the isolated run copy even when the source case already has `constant/g`; the source case remains unchanged.
- Gravity parsing accepts both common dimensioned-vector value forms and rejects zero or non-finite vectors.
- `checkMesh` is executed only when the required `polyMesh` core files are present. The incomplete-mesh negative-path test now removes those files from its temporary run copy, so it remains deterministic on workstations that have a complete source mesh.
- The solver-preflight unit test clears optional physics source dictionaries in its temporary run copy to test the missing-rack-physics gate independently of workstation-specific case additions.
- Reports reconcile an overall `blocked_mesh` run state with the mesh audit section. If the stored audit claims PASS at the same time that the run manifest says `blocked_mesh`, the report marks the gate BLOCKED and records the contradiction rather than presenting a misleading PASS.

The patch changes application source, tests and package version only. It does not modify the registered CFD source case or any existing run.
