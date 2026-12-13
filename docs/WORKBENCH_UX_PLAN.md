# PEx Workbench UX Direction

The product should not expose one top-level tab for every engineering noun. The primary navigation is an eight-stage process; each stage is a workbench with multiple contextual sections, tables, property editors and checks.

## Information architecture

### Primary workflow (8 stages)

| Stage | What the user does | Main workbench content | Principal output |
|---|---|---|---|
| Define | Explain the problem and evidence needed | Brief, objectives, operating envelope, acceptance criteria, data register | Engineering brief |
| Model | Describe the physical asset | CAD/envelope, equipment/HVAC library, coordinate systems, fluid/solid/porous regions, named boundaries | Physical model definition |
| Physics | Select the governing phenomena | Equation sets, material properties, turbulence/closure models, source terms, initial and boundary conditions, coupling graph | Physics model |
| Mesh | Plan and inspect discretisation | Global sizing, local controls, boundary layers, quality metrics, mesh studies | Mesh and mesh-quality evidence |
| Solve | Configure and run compatible solvers | Adapter capability matrix, numerical schemes, linear/nonlinear controls, time stepping, parallel/HPC, restart and run monitor | Reproducible solver run |
| Verify | Assess numerical credibility | Mesh convergence, residuals, conservation, benchmark/measurement comparison, uncertainty | Verification and validation record |
| Explore | Interpret solution data | 3D viewport, contours, slices, vectors, streamlines, probes, XY plots, derived quantities and comparisons | Engineering findings |
| Deliver | Communicate and archive | Report builder, figures, assumptions, provenance, input hashes, model/run manifest | Reproducible deliverable |

## Common stage layout

Each stage should use the same structure rather than a different page design:

1. **Context** — what this stage is for, its dependencies and the decisions being made.
2. **Inputs** — well-labelled engineering fields with units, definitions and source/provenance.
3. **Model editor** — stage-specific tables, 3D views, graphs or property controls.
4. **Expert controls** — collapsed by default in Basic mode; expanded progressively in Advanced and Expert modes.
5. **Checks** — blocking errors, warnings, assumptions and unresolved dependencies.
6. **Outputs** — the stage artefacts, with links to dependent stages.

## Guidance profiles

- **Basic:** task-oriented wizard, engineering-language descriptions, application presets and conservative defaults. Every default is visible and editable; assumptions are recorded.
- **Advanced:** material and equipment performance data, region-specific mesh controls, closure models, numerical tolerances and study controls.
- **Expert:** equation and constitutive choices, source terms, discretisation schemes, coupling algorithms, solver controls, parallel decomposition, restart and custom derived fields.

Profile level is a view over the same project schema. It must not create incompatible Basic/Expert project formats.

## Interaction between terminal and desktop

Both clients use the same stage catalogue, project schema, validation services and adapter capability registry. The terminal is a first-class guided interface, not a second product with a different stage order. A project created with `pex guide` must open in the desktop app without conversion, and vice versa.

The first implementation in this upgrade provides:
- Shared eight-stage metadata.
- A linear guided terminal questionnaire with Basic/Advanced/Expert profiles.
- A desktop navigation consolidation from eleven top-level pages into eight vertically scrollable workbenches.
- Shared workspace persistence, project-definition validation, JSON specification export and Markdown project-definition report.

## Next GUI engineering milestones

1. Replace passive geometry dimensions with a viewport-backed parametric geometry editor; then add STEP/IGES import, named selections and geometry checks.
2. Provide an equipment library for racks, fans, AHUs, grilles, diffusers, ducts, pumps, heat exchangers and heat sources, with parameter templates and performance curves.
3. Add a region/patch tree linked bidirectionally to geometry selections.
4. Add material and physical-model databases with units, temperature dependence and provenance.
5. Add a physics dependency graph that explains which conservation equations, closures, material properties and boundary conditions are required.
6. Add mesher adapters and interactive mesh-quality views.
7. Gate solver launch through a capability registry; show unsupported mappings explicitly rather than silently dropping settings.
8. Add native field visualisation and plotting, then report figures and provenance automatically.

## Design constraints

- No hidden solver defaults: display and record them in the project/run manifest.
- Units are mandatory for dimensional quantities; support SI first and conversions explicitly.
- Geometry, project specification, solver case and result data remain separately traceable.
- Do not silently overwrite imported or source solver cases.
- A successful form validation is not numerical verification or physical validation.
- Basic mode must be simpler, not less rigorous; Expert mode must expose control, not bypass checks.
