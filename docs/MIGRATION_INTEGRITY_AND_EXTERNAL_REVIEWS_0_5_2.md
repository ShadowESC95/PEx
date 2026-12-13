# PEx 0.5.2 — Migration integrity and external review evidence

## Why this update exists

The first migration attempt established that a review command could create new files inside an inventoried project workspace. Those files were legitimate review evidence, but they changed the workspace's exact tree shape and therefore correctly blocked a hash-protected rollback.

The 0.5.2 update prevents this class of operator error and narrows the time window between validation and each directory rename.

## Changes

### Project review outputs

`pex project review` now accepts:

- `--report-dir <directory>` to write `latest.json` and `latest.md` outside the project root. An explicit directory inside the project root is rejected.
- `--no-write-report` to execute all review checks without writing report files.

The existing default is retained for compatibility: without either option, reports are still written under `<project>/reports/design-review/`.

### Migration apply safeguards

During `pex project migrate ... --apply`, the migration engine now:

1. Performs the existing whole-plan shape and SHA-256 preflight.
2. Re-hashes each source tree immediately before its individual rename.
3. Re-hashes every destination tree again after all moves have completed.
4. Writes catalogue and path-alias metadata only after that final all-destination verification passes.
5. Records the per-source and final verification evidence in the external journal.

A mismatch stops migration before the next rename or before metadata updates, as applicable. Existing integrity protection is not relaxed; extra or changed files remain blockers for rollback.

## Recommended migration procedure

Run review evidence outside the repository. Example:

```bash
export PEX_ROOT="$HOME/Desktop/PEx"
export MIGRATION_ROOT="$HOME/Desktop/PEx_Migration_20261212"
mkdir -p "$MIGRATION_ROOT/reviews"

.venv/bin/pex project review "$PEX_ROOT/projects/data-centre-v6" \
  --reserve-gib 0 \
  --report-dir "$MIGRATION_ROOT/reviews/data-centre-v6"
```

Alternatively, use `--no-write-report` when the report itself is not needed.

Before migration, close PEx GUI and stop normal solver, mesher, rendering and test work that could write to any selected source tree. Do not terminate processes blindly. Generate a fresh hash inventory outside the PEx root, build a new plan from that inventory, then perform a hash-verifying dry run:

```bash
.venv/bin/pex project migrate "$MIGRATION_ROOT/plan/migration-plan.json" --verify-hashes
```

Only after reviewing every source/destination pair and a READY result should apply be executed with a new journal outside the PEx root:

```bash
.venv/bin/pex project migrate "$MIGRATION_ROOT/plan/migration-plan.json" \
  --apply --journal "$MIGRATION_ROOT/journal/migration.json"
.venv/bin/pex project migrate-verify "$MIGRATION_ROOT/journal/migration.json"
```

Do not run the default project review after migration if it would write inside a migrated workspace. Use `--report-dir "$MIGRATION_ROOT/reviews/<project>-post-migration"` instead. Do not run a solver, mesher or renderer against the migrated source trees while migration acceptance or rollback remains open.

## Operational boundary

The additional hash barriers reduce the race window but cannot prevent an unrelated process from writing immediately after the final verification. PEx does not claim an operating-system-wide filesystem freeze. The operator must keep the selected source and destination trees quiescent from inventory generation through migration acceptance. The migration journal and hash verification remain the authoritative evidence; do not bypass blockers by editing the journal or manually moving trees.
