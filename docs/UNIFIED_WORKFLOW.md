# PEx Unified Engineering Workflow — Phase 2

PEx uses one ordered workflow catalogue in both terminal and desktop surfaces:

1. **Define** — engineering brief, goals, operating conditions, assumptions, acceptance criteria, data.
2. **Model** — geometry, equipment/HVAC, physical regions and boundary conditions.
3. **Physics** — governing phenomena, material/closure models, sources and coupling intent.
4. **Mesh** — global/local resolution, boundary layers, quality and sensitivity strategy.
5. **Solve** — compatible adapter, solver formulation, numerical controls, resources and execution.
6. **Verify** — mesh, convergence, conservation, sensitivity and validation evidence.
7. **Explore** — 3D fields, slices, vectors, streamlines, plots, probes and derived metrics.
8. **Deliver** — reproducible report, provenance, figures, machine-readable project specification.

## Guidance profiles

- **Basic:** prompt-driven, sensible defaults, physical explanations and minimal specialist controls.
- **Advanced:** exposes model closure choices, equipment performance data, local mesh controls, numerical tolerances and sensitivity controls.
- **Expert:** exposes equation/constitutive choices, source terms, discretisation, coupling, HPC/restart controls and verification strategy.

A profile changes how much detail is shown, not the underlying project meaning or data schema.

## Terminal

After installation, run:

```bash
pex guide
pex guide --profile Advanced
pex guide --profile Expert --directory ./my-model
pex guide stages
pex guide validate ./my-model
```

The guided command creates the same `pex-workspace.json` document used by the desktop application and writes a solver-neutral JSON export plus a Markdown project-definition report.

## Desktop

The desktop sidebar is consolidated from 11 individual pages into 8 stages. Former subpages are placed into one continuous, scrollable engineering stage, so the top-level navigation is shorter while keeping the existing input controls available. The stage catalogue drives the GUI navigation labels and ordering.

## Engineering contract and honest limits

The guided wizard creates and validates a project definition. It does not silently generate solver input or launch unsupported simulations. Solver execution remains gated by adapter capability checks. A successful project-definition check is not numerical verification or physical validation.

The initial GUI consolidation uses existing form controls and workspace schema. It does not yet provide native CAD editing, meshing, solver result rendering or coupled multiphysics execution. Those remain explicit subsequent engineering work packages.


## Shared automated project review (PEx 0.4.0)

The GUI Verify page and the CLI `pex project review` command call the same non-destructive review service. It groups checks under the eight stage IDs above and writes `reports/design-review/latest.json` and `latest.md`. The reports retain evidence and a corrective action for each finding.

Core project checks are stage-oriented:

| Stage | Example checks |
|---|---|
| Define | Workspace/project manifest schema, project identity, brief, input data and report path |
| Model | Canonical engineering-model schema, positive geometry, region/material/geometry references, boundary references and asset links |
| Physics | Selected governing physics, material/physics records and domain-specific source/constitutive checks supplied by an extension |
| Mesh | Mesh engine and characteristic size consistency, registered mesh asset presence; run-specific mesh checks are provided by the relevant meshing/solver adapter |
| Solve | Adapter registry, native capability screen, PEx-verified mapping status, executable discovery, available disk reserve and managed-run manifest |
| Verify | Verification plan, and run-specific convergence/conservation/mesh evidence when the adapter or result validator supplies it |
| Explore | Result catalogue and referenced output availability |
| Deliver | Writable report location and reproducible evidence report |

The review reuses invariants exercised by PEx's automated tests, but it does not run the developer test suite against project files. This is deliberate: tests protect the PEx implementation, while design review checks the engineer's current project. Domain plug-ins are discovered through the `pex.review_providers` entry-point group and must return findings against the shared stage IDs.

Use: `pex project review <project> [--run <managed-run>] [--reserve-gib 4] [--hash-assets] [--fail-on-warning]`. `--hash-assets` is optional because hashing multi-gigabyte CAD/mesh/CFD folders can be expensive. By default, the command exits 0 when it successfully writes the review evidence, even when the design is BLOCKED; the report status is not a process error. For CI/release gates, `--fail-on-blocker` returns 2 when blockers remain, and `--fail-on-warning` returns 3 when warnings remain. If both gates are supplied, blocker failure (2) takes precedence.

A solver executable or native solver capability is not enough for solver handoff. PEx reports handoff ready only after the selected adapter declares complete verified canonical-model mappings and the required executable is found. Run-specific preflight must still be passed before execution.

## Example projects are optional plug-ins

Data Centre v6 is a reference example, not a required application mode. Its detailed rack/thermal/OpenFOAM review lives in `pex.projects.review_plugins.datacentre_v6` and is activated only for the matching example manifest. The same PEx stage and review engine can support projects from other engineering disciplines without inheriting Data Centre assumptions.
