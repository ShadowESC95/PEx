# Phase 6/7 worked command sequence

This example assumes an engineering project already exists and has at least one fluid region and Air material. Replace all placeholder IDs with the IDs printed by `pex model list PROJECT` or `pex physics show PROJECT`.

```bash
PROJECT=projects/ventilation-study

# 1. Inspect model and physics catalogue.
.venv/bin/pex model show "$PROJECT"
.venv/bin/pex model list "$PROJECT"
.venv/bin/pex physics catalog

# 2. Initialise shared physics config.
.venv/bin/pex physics init "$PROJECT" --profile basic
.venv/bin/pex physics show "$PROJECT"

# 3. Add heat transfer if the project has compatible fluid/solid domains.
.venv/bin/pex physics add "$PROJECT" --model heat_transfer \
  --name "Room thermal transport"

# 4. Review the current solver families and local executable paths.
.venv/bin/pex solver catalog
.venv/bin/pex solver coupling-catalog
.venv/bin/pex solver probe

# 5. Select a solver profile for screening (selection does not enable execution).
.venv/bin/pex solver select "$PROJECT" --adapter openfoam-foundation14

# 6. Validate and export solver-neutral intent.
.venv/bin/pex physics validate "$PROJECT"
.venv/bin/pex solver check "$PROJECT"
.venv/bin/pex physics export "$PROJECT"
```

For a project with actual structural domains, add a `structural_mechanics` instance and attach `young_modulus_pa` and `poisson_ratio` material laws to the solid material. For coupled simulations, configure two enabled physics instances and use `pex physics coupling-add` with a persistent surface named selection, compatible source/target regions, explicit exchanged fields and units, scheme, mapping and time window.

Do not treat this example as a ready-to-run solver recipe. The export is a solver-neutral specification and explicitly marks `solver_input_generated=false`.
