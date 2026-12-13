# PEx Desktop — Phase 1 upgrade

**PEx — Physics/Engineering Computer-Aided** is evolving from a CLI-first multiphysics orchestration backend into a cross-platform engineering desktop environment. This upgrade adds the first Qt desktop workspace as an optional layer over the existing Python package. The CLI remains supported.

## What this release adds

- Desktop window with an engineering workflow navigator and Basic / Advanced / Expert guidance levels.
- Project creation, opening and atomic local saving.
- A versioned `pex-workspace.json` stored in the selected project folder. This is separate from solver case directories and does not alter source simulation cases.
- Engineering brief, objectives, acceptance criteria, operating conditions, assumptions and input-data register.
- Geometry envelope and equipment / HVAC register for fans, AHUs, server racks, diffusers, return grilles, ducts, heat exchangers and heat sources.
- Physical region register and boundary-condition register.
- Mesh strategy and quality checklist.
- Physics-domain selection and constitutive / closure model descriptors.
- Solver selection and numerical-control fields.
- Project-definition verification findings.
- Result-file register, CSV preview, and open-with-system-viewer support.
- Markdown project-definition report and solver-neutral JSON specification export.
- Read-only diagnostics through the existing `pex status`, `pex system-info` and `pex probe` commands.

## Important engineering boundary

This is the first **desktop project-definition release**, not yet a full integrated CAD / meshing / multiphysics solver interface. The GUI stores structured model intent and runs structural checks. It does **not** claim that a project specification is a valid OpenFOAM, Elmer or Code_Saturne case. It does not modify solver input decks, launch a simulation from the new project schema, or certify engineering correctness. That is deliberate: solver generation and execution must be enabled only after a capability-aware adapter maps and validates geometry, regions, material models, boundary conditions, coupling and numerical settings.

Existing PEx CLI workflows and solver runs remain available. The toolchain page invokes only the known read-only diagnostics in this release.

## Install on the existing PEx checkout

1. Download and extract this upgrade bundle.
2. From the extracted bundle, run the installer against the existing repository:

```bash
python install_gui.py ~/Desktop/physics-guidance-main/PEx
```

The installer backs up an existing `src/pie/gui` folder before copying the new one. It installs PySide6 into the repository's `.venv` if found.

3. Launch from the PEx repository root:

```bash
cd ~/Desktop/physics-guidance-main/PEx
.venv/bin/python -m pex.gui.app
```

If PySide6 is not installed, install it with:

```bash
.venv/bin/python -m pip install 'PySide6>=6.10.1,<7'
```

Python 3.14 support is available in the PySide6 6.10.1 release line and later. Check your platform's Qt runtime requirements if launching on a minimal Linux installation.

## First-use workflow

1. Choose **New project** and create a project folder separate from any read-only source CFD case.
2. Enter the problem statement, objectives, acceptance criteria and operating conditions.
3. Describe the room / system dimensions and add equipment such as racks, fans, AHUs, diffusers, returns, ducts and heat sources.
4. Define fluid, solid and porous regions; create inlet, outlet, wall and interface boundaries with explicit physical quantities and units.
5. Set the mesh strategy, physical models and solver intent.
6. Run project-definition checks and resolve blocking errors.
7. Attach solver results when available; preview CSV data or open field files in an external viewer.
8. Generate a Markdown project-definition report and export `pex-project-spec.json`.

## Files created in a workspace

- `pex-workspace.json` — editable GUI project document.
- `pex-project-spec.json` — portable, solver-neutral export. It explicitly states that no solver input has been executed.
- `reports/engineering-project-definition.md` — human-readable project-definition report.

## Tests

The pure-Python workspace tests are in `tests/unit/test_pex_gui_workspace.py`. They do not require PySide6:

```bash
PYTHONPATH=src python -m pytest tests/unit/test_pex_gui_workspace.py -q
```

The GUI itself requires the optional PySide6 dependency.

## License note

PySide6 is distributed under Qt for Python's LGPLv3 / GPLv2 or commercial licensing options. Review and comply with the applicable license terms when distributing PEx binaries or installers. The GUI dependency is optional; the core and CLI do not require Qt.


## PEx 0.4.0 — common staged review in GUI and CLI

The desktop application and CLI now use the same project review service. The Verify page presents:

- A summary row for each of the eight shared engineering stages.
- Individual check results, evidence and recommended corrective actions.
- A current/stale indication so a report cannot silently be treated as valid after the project is edited.
- Links to the latest JSON and Markdown evidence report.

Run the same review from the terminal with:

```bash
.venv/bin/pex project review ./projects/my-project
```

The review is a staged engineering design check, not an execution command. It does not modify source assets or run a solver. It validates what is declared and available, and it clearly reports when a solver mapping or post-run evidence is not yet verified. A discipline-specific extension can add further checks to Define, Model, Physics, Mesh, Solve, Verify, Explore or Deliver.

### Review checks and software tests

PEx keeps two complementary test layers:

1. **Developer regression suite** (`pytest`) protects PEx code: schema validation, CLI commands, GUI construction, case preparation, source immutability, hash-drift refusal, incomplete-mesh blocking, solver preflight and result/report workflows. These unit/integration tests are not run blindly against an engineer's production project.
2. **Project design review** reuses the same engineering invariants as project-level checks: schema and reference integrity, asset presence, physical model selection, mesh-control consistency, adapter capabilities, free-space reserves, run provenance, result availability and discipline-specific checks. It is safe to run on an engineer's project at each stage.

The two layers complement one another: pytest verifies that PEx behaves as designed; the project review verifies that the current engineering design contains the information and evidence required by the next stage.

### Example scope

Data Centre v6 is listed under **Examples** and is an optional demonstration template. Its rack, thermal and OpenFOAM checks are delivered by a review extension. The general PEx project structure and stage order are discipline-neutral. A mechanical, electromagnetics, thermal or coupled multiphysics project uses the same base workflow and can supply its own checks.


## PEx 0.4.1 — project layout v2

New Project asks for an initial discipline template. The selected template creates a project root containing shared `design/`, `shared/`, `studies/`, `verification/`, `validation/`, `reports/` and `archive/` folders, plus the chosen discipline areas such as `CAD/`, `BIM/`, `CFD/`, `THERM/`, `MECH/`, `ELEC/` and `MULTIPHYSICS/`. The same layout engine is used by `pex project create`, so projects created from the GUI and CLI have the same structure. The default engineering brief starts discipline-neutral: it does not assume fluid regions, heat-transfer physics or OpenFOAM.

Use the **Open folder** button in the project header (or File → Open project folder) to inspect the active project in the system file manager. Existing workspaces are not rearranged when opened. To preview missing folders or add them safely, use `pex project layout <project>` and `pex project layout <project> --apply`. The latter is additive and never moves or deletes existing data.

To inventory the PEx repository before any legacy migration, run `pex project audit-tree <PEx-root> --output <report-directory>`. This produces read-only JSON and Markdown reports; it does not modify the repository.
