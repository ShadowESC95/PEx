# PEx 0.5.3 — Engineering Review Evidence Corrections

## Purpose

PEx 0.5.3 improves the evidence used by the Data Centre v6 reference review and makes OpenFOAM Foundation environment detection work when `foamVersion` is a sourced shell function rather than an executable on `PATH`.

This update is a review/detection change. It does not modify any engineering project, OpenFOAM case, mesh, field, solver dictionary, run result, report, migration journal or source bundle.

## Changes

### Initial field / mesh topology

The former check warned whenever `0/T` was uniform and `0/h` was nonuniform. That heuristic does not establish thermodynamic inconsistency.

The new check reads the `internalField` declaration for scalar `0/T` and `0/h`, including ASCII/binary format headers and gzip-compressed fields. Uniform scalar fields are treated as mesh-size agnostic. Nonuniform scalar lists are compared with the cell count declared by `system/blockMeshDict`.

A mismatch is reported as an initial-field/mesh compatibility warning. The report also records the optional `0/T.preRackHeat` backup field as provenance only and detects the `controlDict` restart selection (for example `startFrom latestTime`, selected time `8`). The check explicitly does **not** certify thermodynamic equivalence or rewrite any field.

The cell-count basis is labelled `system/blockMeshDict`; it is a declared mesh count, not a substitute for an independent `checkMesh` run.

### Existing mesh versus mesh regeneration

The review now reports availability of the five core `constant/polyMesh` files separately from snappyHexMesh regeneration inputs.

- Existing mesh-file availability confirms only that the core files are present.
- Mesh quality still requires a `checkMesh` audit.
- Missing snappyHexMesh surfaces continue to warn that regeneration is unavailable.
- Historical STL geometry is not copied, substituted or inferred to be suitable.

### OpenFOAM Foundation environment detection

`detect_openfoam_installation()` recognises a sourced OpenFOAM Foundation environment through `WM_PROJECT_VERSION` and `WM_PROJECT_DIR`. It also supports an executable `foamVersion` probe when available and searches the declared OpenFOAM installation for `foamRun`, `foamMultiRun`, `simpleFoam` or `pimpleFoam`.

The general tool-discovery list now includes Foundation solver launchers. An environment version is accepted as verified only when its project directory exists; solver executable discovery alone does not assert a version.

### Solver mapping

No canonical-model-to-OpenFOAM mapping capability is added in this release. The existing mapping warning remains until mapping tests and validated input-generation evidence exist.

## Files changed

- `src/pex/projects/design_review.py`
- `src/pex/core/platform_info.py`
- `tests/unit/test_pex_project_review.py`
- `tests/unit/test_pex_platform_info.py` (new)
- `docs/ENGINEERING_REVIEW_EVIDENCE_FIXES_0_5_3.md` (new)
- `pyproject.toml` (version 0.5.3)

## Install

From the extracted update directory:

```bash
python3 apply_update.py --target ~/Desktop/PEx --dry-run
python3 apply_update.py --target ~/Desktop/PEx --apply
cd ~/Desktop/PEx
.venv/bin/python -m pip install -e ".[ui,dev]" --no-deps
.venv/bin/python -m compileall -q src/pex
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion .venv/bin/python -m pytest -q
```

The installer backs up every replaced file under `archive/patch-backups/` and does not change project data.
