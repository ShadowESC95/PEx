# PEx 0.5.0 — Repository migration engine

PEx 0.5.0 introduces a reversible repository migration engine. It does not
perform a migration at install time. All directory moves require an explicit
`pex project migrate PLAN --apply` invocation and an external journal path.

## Migration profile included with this release

The inventory supplied on 12 December 2026 supports five moves:

| Source | Destination | Treatment |
|---|---|---|
| `CFD/DATA_CENTRE` | `examples/data-centre-v6/source-bundle` | Entire source bundle; all historical variants retained |
| `projects/data-centre-v6` | `examples/data-centre-v6/workspace` | Imported workspace and managed run retained |
| `projects/data-centre` | `examples/data-centre-v6/legacy-import` | Legacy import record retained |
| `runs/openfoam` | `examples/data-centre-v6/cfd/runs/openfoam` | Historical runs, study folders, diagnostics and lineage retained |
| `projects/ventilation-study` | `examples/ventilation-study` | Reference workspace |

The five trees contain 12,250 files, 3,637 directories and 15,197,845,720
logical bytes (14.154 GiB). No research, FDS, wind-turbine, archive, backup,
local-environment or platform-code directory is automatically moved.

## Why path aliases are used

The supplied inventory finds 553 text/path references across 66 files and 12
OpenFOAM run manifests. Many are log tails, reports or historical evidence.
The migration deliberately does not bulk-rewrite those strings. Instead it
writes `config/path-aliases.json`, which maps old absolute directory prefixes
to the new canonical locations. `pex project resolve-path` exposes this
resolver, and the Data Centre source-case resolver uses it after migration.

Run manifests are hash-preserved. `migrate-verify` checks that each moved
`run.json` retains resolvable `source_case` and `study_source_run` paths.

## Install

The update installer requires PEx 0.4.3 and backs up each replaced file under
`PEx/archive/patch-backups/`. It does not move project or engineering data.

```bash
cd ~/Downloads/PEx_Repository_Migration_Engine_v0.5.0
python3 apply_update.py --target ~/Desktop/PEx --dry-run
python3 apply_update.py --target ~/Desktop/PEx --apply

cd ~/Desktop/PEx
.venv/bin/python -m pip install -e ".[ui,dev]" --no-deps
.venv/bin/python -m compileall -q src/pex
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion \
  .venv/bin/python -m pytest -q tests/unit/test_pex_migration.py
```

Run the full regression suite before migration:

```bash
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion \
  .venv/bin/python -m pytest -q
```

## Generate a migration plan

The included `ready-plan/pex-repository-migration-plan.json` is built from the
uploaded hash inventory at `~/Desktop/PEx_Migration_20261212/inventory`.
Alternatively regenerate it on the target machine:

```bash
export PEX_ROOT="$HOME/Desktop/PEx"
export MIGRATION_ROOT="$HOME/Desktop/PEx_Migration_20261212"

.venv/bin/pex project migrate-plan \
  "$MIGRATION_ROOT/inventory/source-hashes-and-tree-inventory.json" \
  --output "$MIGRATION_ROOT/plans/migration-plan.json"
```

## Dry-run and inspect

A normal `migrate PLAN` invocation is read-only. Add `--verify-hashes` to
re-hash all source files during the preview. The apply operation always
verifies every SHA-256 before any move and again after each directory rename.

```bash
.venv/bin/pex project migrate \
  "$MIGRATION_ROOT/plans/migration-plan.json"

.venv/bin/pex project migrate \
  "$MIGRATION_ROOT/plans/migration-plan.json" \
  --verify-hashes
```

A dry-run recalculates the filesystem device of the nearest existing
 destination ancestor. The earlier inventory's `same_filesystem_as_root`
 flag is not treated as authoritative when a nested destination parent did
 not yet exist.

## Apply

Preconditions:

- No solver, mesher, renderer or test process is writing to the source trees.
- The full PEx test suite passes.
- All dry-run blockers are resolved.
- All source hashes match the inventory.
- Every source and its nearest existing destination parent are on the same
  filesystem. Cross-device operations are blocked; this release does not
  silently copy large CFD trees.
- No destination directory already exists.
- The journal is outside the PEx root.

```bash
mkdir -p "$MIGRATION_ROOT/journal"

.venv/bin/pex project migrate \
  "$MIGRATION_ROOT/plans/migration-plan.json" \
  --apply \
  --journal "$MIGRATION_ROOT/journal/pex-layout-migration.json"
```

Each move is a same-filesystem directory rename. After each move the engine
checks directory names, file names, file counts, logical bytes and every
SHA-256. A failure stops subsequent operations and leaves a journal for
inspection and rollback.

## Verify

```bash
.venv/bin/pex project migrate-verify \
  "$MIGRATION_ROOT/journal/pex-layout-migration.json"

.venv/bin/pex project resolve-path \
  "~/Desktop/physics-guidance-main/CFD/DATA_CENTRE/variants/ventilated_room_v6_porous_racks" \
  --root "$PEX_ROOT"

.venv/bin/pex project tree "$PEX_ROOT/examples/data-centre-v6" --depth 6
```

The verifier re-hashes the moved trees, verifies catalog/alias metadata and
checks run manifests under the moved example roots. It does not certify CFD
physics or solver convergence.

## Roll back

Rollback restores metadata files and renames the moved trees back to their
original paths in reverse order. It refuses to overwrite an occupied original
path or roll back a destination whose contents have changed since migration.

```bash
.venv/bin/pex project migrate-rollback \
  "$MIGRATION_ROOT/journal/pex-layout-migration.json"
```

## Explicit exclusions

`CFD/FDS`, `CFD/WIND_TURBINE`, `diffusion`, `experiment`, `MECH`, `PF`,
`THERM`, `validation`, `foam`, `.pie_backups` and `archive` are left untouched.
Their ownership/dependency mapping is a separate follow-up stage.

## Current limitations

- This release provides a safe CLI migration engine and central path-alias
  service. A dedicated GUI migration review panel is a subsequent UI task.
- Historical free-text logs and report tails are preserved, not rewritten.
- The project/example catalog is updated, but independent research folders
  still require a human-reviewed ownership map.
- Directory moves are same-filesystem renames only. Cross-filesystem staged
  copy/check/switch/rollback is not enabled in this release.
