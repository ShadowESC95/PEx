# PEx 0.5.4 — Migrated-layout test and OpenFOAM discovery fix

## Why this update exists

After the repository migration, the Data Centre source tree moved from
`CFD/DATA_CENTRE` to `examples/data-centre-v6/source-bundle`. The production
workspace and registered example paths were repaired, but the Data Centre
workflow test module still hard-coded the pre-migration location. This caused
fixture setup and source-inspection tests to fail even though the source bundle
was present at its canonical migrated path.

The OpenFOAM detector also searched PATH and a machine-wide `/opt/openfoam14`
fallback before looking under the explicitly sourced `WM_PROJECT_DIR`. On a
machine with more than one OpenFOAM environment, this could report an
executable from the wrong installation.

## Changes

- Data Centre workflow tests locate the canonical migrated source bundle first
  and retain compatibility with the legacy `CFD/DATA_CENTRE` layout.
- OpenFOAM executable discovery now prioritises `FOAM_APPBIN`,
  `FOAM_USER_APPBIN`, `WM_PROJECT_DIR`, and `FOAM_INST_DIR` before PATH and
  hard-coded fallbacks.
- Added a regression test proving that a sourced project directory takes
  precedence over a different executable found on PATH.
- Bumped the PEx package version to 0.5.4.

## Scope and safety

This update modifies platform discovery and test infrastructure only. It does
not change the Data Centre example, imported workspace, source hashes, OpenFOAM
case, mesh, fields, time directories, results, migration journal or design
review evidence. It does not claim that the canonical engineering model is
mapped to OpenFOAM inputs.
