# Phase 6 — Physics Workbench

## 1. Purpose

Phase 6 gives PEx a common, versioned way to describe the physical systems an engineering project intends to solve. The workbench records equations and model formulations, links physics instances to physical regions, tracks material-property laws, records source terms and defines coupling relationships.

It is a **physics definition and validation layer**, not a numerical solver. The equation catalogue is explanatory model metadata. A solver adapter must still prove that it can translate a specific formulation, material law, boundary condition, source term and mesh into an executable native case.

## 2. Shared files

Each project stores:

```text
<project>/
├── engineering-model.json
├── physics/
│   └── physics-config.json
├── solver/
│   └── adapter-selection.json
├── reports/
│   └── physics-solver-readiness.json
└── exports/
    └── physics-solver-spec.json
```

`engineering-model.json` remains the canonical geometry/equipment/material/region/boundary model. The physics sidecar refers to its stable model ID, region IDs and named-selection IDs. It does not duplicate geometry.

## 3. Start a physics project

Initialise from an existing engineering model:

```bash
.venv/bin/pex physics init projects/ventilation-study --profile basic
```

Available user profiles:

- `basic`: guided choices and standard assumptions.
- `advanced`: exposes coupling and temperature-dependent material-law editing.
- `expert`: also exposes explicit source-term metadata and advanced parameter editing.

Inspect the catalogue and current configuration:

```bash
.venv/bin/pex physics catalog
.venv/bin/pex physics show projects/ventilation-study
```

Add a physics instance:

```bash
.venv/bin/pex physics add projects/ventilation-study \
    --model heat_transfer \
    --name "Room air and equipment heat transfer"
```

If `--region-ids` is omitted, PEx selects regions whose roles match the catalogue entry. For multi-domain physics such as conjugate heat transfer, review all assigned fluid and solid regions after creation.

## 4. Catalogue content

The catalogue includes:

| Model key | Example formulations | Required domain roles |
|---|---|---|
| `fluid_flow` | incompressible, low-Mach, compressible | fluid |
| `heat_transfer` | solid conduction, fluid energy, conjugate heat transfer | fluid and/or solid |
| `porous_media` | Darcy, Darcy–Forchheimer | porous |
| `species_transport` | passive scalar, multi-species, reacting species | fluid |
| `structural_mechanics` | linear static, linear transient, modal | solid |
| `electromagnetics` | electrostatic, magnetostatic, harmonic | solid |
| `radiation` | surface-to-surface, P1, discrete ordinates | fluid and/or solid |
| `acoustics` | Helmholtz frequency-domain, linearised frequency-domain | fluid |

The catalogue records concise governing-equation references, boundary-condition guidance, assumptions and benchmark suggestions. The equations are not a complete derivation, a discretisation specification or proof of solver support.

### Illustrative equations

Incompressible flow:

\[
\nabla\cdot\mathbf{u}=0
\]

Conservative momentum form:

\[
\frac{\partial(\rho\mathbf{u})}{\partial t}
+\nabla\cdot(\rho\mathbf{u}\otimes\mathbf{u})
=-\nabla p+\nabla\cdot\boldsymbol{\tau}+\rho\mathbf{g}+\mathbf{S}_m
\]

Solid heat conduction:

\[
\rho c_p\frac{\partial T}{\partial t}-\nabla\cdot(k\nabla T)=\dot Q
\]

Small-strain structural kinematics:

\[
\boldsymbol\epsilon=\tfrac12[\nabla\mathbf{u}+(\nabla\mathbf{u})^T]
\]

These are explanatory references. The chosen adapter must specify the supported variables, discretisation, constitutive laws, boundary conditions and sign conventions.

## 5. Material properties and laws

The Phase 3 material model holds baseline scalar properties such as density, dynamic viscosity, specific heat and thermal conductivity. Phase 6 adds temperature-dependent property-law records in `physics-config.json`.

Supported law forms:

- `constant`: one coefficient.
- `linear`: `[a0, a1]`, interpreted as `a0 + a1*(T-Tref)`.
- `polynomial`: coefficients in increasing powers of `(T-Tref)`; the exact convention must be preserved during adapter mapping.
- `tabulated`: at least two strictly increasing temperature/value records.

Each law has an explicit unit string, reference temperature, optional validity interval, uncertainty percentage, source and revision. PEx does not extrapolate or silently clamp values. Adapter mapping must decide how to handle out-of-range values and must report that decision.

Formulation-specific catalogue requirements include:

| Physics formulation | Example required law keys |
|---|---|
| Species transport | `mass_diffusivity_m2_s` |
| Linear structural mechanics | `young_modulus_pa`, `poisson_ratio` |
| Electrostatics | `relative_permittivity` |
| Magnetostatics | `relative_permeability` |
| Harmonic electromagnetics | relative permittivity, relative permeability and electrical conductivity |
| Acoustics | `speed_of_sound_m_s` |

Radiation emissivity is a surface property. It must be assigned to participating surfaces/boundaries in a future surface-property model; this release does not incorrectly require one bulk emissivity value for every fluid/solid region.

Example structural material laws:

```bash
.venv/bin/pex physics material-law-add projects/structural-study \
    --material-id MATERIAL_UUID --property young_modulus_pa --units Pa \
    --coefficients 6.9e10 --law constant --source "Material datasheet"

.venv/bin/pex physics material-law-add projects/structural-study \
    --material-id MATERIAL_UUID --property poisson_ratio --units 1 \
    --coefficients 0.33 --law constant --source "Material datasheet"
```

A material can have one active law per property key. Update the existing law rather than storing competing active definitions.

## 6. Source terms

Source terms are strongly typed metadata linked to a physics instance and one of its assigned regions. They record:

- target variable;
- expression string;
- units;
- sign convention;
- reference and notes.

Example:

```bash
.venv/bin/pex physics source-add projects/ventilation-study \
    --physics-instance FLUID_PHYSICS_UUID \
    --region FLUID_REGION_UUID \
    --target-variable momentum \
    --expression "-K*U" \
    --units "N/m3" \
    --sign-convention solver_specific \
    --reference "Porous media design specification"
```

The expression is **never evaluated as Python or interpreted as executable code**. It is not dimensionally parsed by this release. The eventual solver adapter must parse/translate only a documented safe expression subset, validate dimensions, identify sign convention, and refuse unsupported expressions.

## 7. Multiphysics coupling

A coupling edge records source and target physics instances, source/target regions, an optional persistent surface named selection, exchanged fields and units, mapping method/constraint, coupling scheme, time window and convergence controls.

Example with two previously configured physics instances:

```bash
.venv/bin/pex physics coupling-add projects/coupled-project \
    --name "Fluid-to-solid thermal exchange" \
    --source-instance FLUID_PHYSICS_UUID \
    --target-instance SOLID_HEAT_PHYSICS_UUID \
    --source-region FLUID_REGION_UUID \
    --target-region SOLID_REGION_UUID \
    --interface-selection INTERFACE_SELECTION_UUID \
    --source-field Temperature --target-field Temperature --units K \
    --scheme serial_implicit --mapping nearest_projection \
    --backend precice --time-window-s 0.001
```

Coupling schemes can be serial or parallel, explicit or implicit. In serial execution, participants are staggered; in parallel, they run simultaneously. An implicit scheme iterates participants within a time window until the configured convergence condition is met. Exact support and the required participant-side adapter API must be verified for the installed preCICE and solver versions.

PEx currently stores this intent only. It does not create preCICE XML, participant configurations, map surface data or launch coupled participants.

### Formulation-aware guided selection

`pex physics init` and the interactive wizard choose a formulation compatible with the physical region roles already present in `engineering-model.json`. For heat transfer, a project with both fluid and solid regions selects `conjugate_heat_transfer`; a fluid-only project selects `fluid_energy`; a solid-only project selects `solid_conduction`. The GUI updates the required-role guidance and, when creating a new instance, the suggested region assignment as the formulation changes. Existing instance assignments are not silently overwritten.

### Tabulated material properties

A temperature-dependent tabulated law can be added from the terminal with an explicit JSON array:

```bash
.venv/bin/pex physics material-law-add projects/ventilation-study \
    --material-id MATERIAL_UUID \
    --property mass_diffusivity_m2_s \
    --units m2/s \
    --law tabulated \
    --table-json '[{"temperature_K":280,"value":2.0e-5},{"temperature_K":320,"value":2.5e-5}]' \
    --valid-min-K 280 --valid-max-K 320 \
    --source "Measured material data, report ABC-123"
```

Temperatures must be positive, strictly increasing and consistent with the declared validity interval. Values are stored as data; PEx does not evaluate arbitrary expressions or extrapolate the table in this release.

## 8. Validation

```bash
.venv/bin/pex physics validate projects/ventilation-study
```

Validation checks:

- engineering-model ID consistency;
- known physics key and formulation;
- enabled physics has assigned regions;
- region IDs and roles;
- required baseline material properties;
- required formulation-specific material laws;
- porous region constitutive configuration;
- source-term physics/region references;
- coupling participants, region assignments and interface selection dimension;
- coupling time-window presence for preCICE;
- solver catalogue native-capability candidates and PEx mapping status.

The command returns exit status 1 when blocking errors exist. Warnings are non-blocking but should still be resolved or accepted explicitly by the engineering lead.

The report is written to `reports/physics-solver-readiness.json`.

## 9. Desktop workbench

Open an engineering project, enter Engineering Model Studio, then select **Physics & Solver Workbench**.

The left side contains the equation catalogue and configured instances. The central panel presents the selected model, equation references, formulation, region IDs and assumptions. The right side screens the chosen solver profile and can probe executable paths. The bottom panel displays validation findings.

Profiles progressively expose controls:

- Basic: physics selection and region/formulation setup.
- Advanced: coupling graph and material-property laws.
- Expert: source-term metadata as well.

The coupling, material-law and source-term JSON editors are expert-facing schemas, not general-purpose visual equation editors. Invalid JSON or invalid typed records are rejected on save.

## 10. Export

```bash
.venv/bin/pex physics export projects/ventilation-study
```

Exports `exports/physics-solver-spec.json`. This file contains solver-neutral intent and the validation report. Its `solver_input_generated` field remains `false`.
