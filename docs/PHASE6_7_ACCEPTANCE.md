# Phase 6/7 acceptance and verification

## Implemented and tested in this bundle

- Typed physics-instance, coupling, material-law and source-term records.
- Unique ID and one-active-law-per-material-property checks.
- Material-law table monotonicity and selected physical-domain guards (Poisson ratio, positive constitutive quantities, relative constants, emissivity bounds).
- Formulation-specific required-law checks for species transport, structural mechanics, electromagnetics and acoustics.
- Physics/region/material cross references.
- Source-term participant and region assignment checks.
- Coupling participant, region assignment, interface surface and preCICE time-window checks.
- Solver catalogue screening differentiates upstream candidate capabilities from PEx canonical mappings.
- Executable path probe performs discovery only.
- CLI for physics and solver catalogues, setup, selection, coupling, material laws, source terms, validation and export.
- GUI construction test is included and skips cleanly when PySide6 is unavailable in the test environment.

## Test commands

On the user's workstation, run the complete repository suite:

```bash
.venv/bin/python -m pytest tests/unit -q
```

Qt workbench test:

```bash
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion \
  .venv/bin/python -m pytest tests/unit/test_pex_physics_workbench_smoke.py -v
```

## Release gates still outstanding

- Run the Qt smoke test and verify the actual dialog on Linux, Windows and macOS.
- Add dimensional analysis for all material-property laws and source terms.
- Define safe, typed expression syntax and parsing; no `eval` or arbitrary code execution.
- Implement the equation/field/variable registry and boundary-physics compatibility matrix.
- Add exact solver-version capability manifests.
- Implement and benchmark the first canonical OpenFOAM mapping, then Elmer and Code_Saturne mappings.
- Generate and validate native solver cases only after explicit mapping review.
- Implement preCICE participant adapters and integration tests.

A passing schema/CLI test is not a numerical verification result. A successful executable probe is not solver compatibility validation.
