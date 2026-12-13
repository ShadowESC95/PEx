# PEx 0.5.3 validation record

Validation performed in a reconstructed PEx 0.5.2 checkout, overlaid with the exact source files supplied in `PEx_review_source_bundle.zip`.

- Python compile check: passed.
- Focused review/platform tests: **21 passed**.
- Full reconstructed test suite: **170 passed, 8 skipped**.
- The 8 skips are GUI smoke tests requiring PySide6, which is not installed in the build environment.
- Installer dry-run and application are tested against a disposable PEx 0.5.2 checkout.

New test coverage includes:

- mesh-count mismatch in a nonuniform initial field;
- a uniform temperature field not being treated as incompatible solely because it is uniform;
- binary OpenFOAM field list counts read from the text header without parsing binary payloads;
- backup initial field evidence kept separate from active fields;
- `startFrom latestTime` context included in the finding;
- existing polyMesh file availability separated from mesh-quality certification;
- Foundation version detection from `WM_PROJECT_VERSION`/`WM_PROJECT_DIR`;
- discovery of `foamRun` below the declared Foundation installation.

No claim is made that this patch validates thermal physical correctness, validates the solver mapping, or performs an OpenFOAM run.
