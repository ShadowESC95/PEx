# Migration rollback safety — PEx 0.5.1

PEx 0.5.1 changes rollback into a two-phase operation:

1. Preflight every move and metadata action, including already-rolled-back operations.
2. Only after all checks pass, restore metadata and reverse the remaining moves.

A failed preflight makes no filesystem or metadata changes. This prevents a late integrity failure from leaving earlier operations partially rolled back.

Rollback is idempotent across interrupted attempts. Metadata already restored to its recorded original SHA-256 (or absent when it did not exist before migration) is accepted as already restored. Operations already returned to their original source paths are hash-verified and skipped.

The engine still rejects extra, missing or modified files. It does not silently discard generated reports or engineering changes. Before retrying rollback after a review generated files inside a migrated workspace, preserve those files outside the workspace and remove only the known generated artefacts from the migrated tree, then retry. If any unrecognised changes exist, stop and investigate rather than forcing rollback.
