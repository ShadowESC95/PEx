# PEx workflow UX — Basic to Expert

## Shared stage model

| Stage | Basic profile | Advanced profile | Expert profile |
|---|---|---|---|
| Define | Brief, objectives, operating envelope | Acceptance criteria, data provenance, uncertainty | Verification/validation plan, uncertainty budget |
| Model | Dimensions, equipment, inlets/outlets/walls | Assemblies, porous regions, interfaces, named selections | CAD healing, topology, fan curves, spatial profiles |
| Physics | Select application physics and formulation | Materials, turbulence, buoyancy, radiation, source terms | Equation forms, constitutive laws, closures, coupling terms |
| Mesh | Global size, basic refinement | Boundary layers, local sizing, quality metrics | y+, anisotropy, adaptivity, GCI/grid convergence |
| Solve | Choose compatible solver and steady/transient | Numerics, linear solvers, time step, parallel resources | Schemes, preconditioners, nonlinear algorithms, HPC scheduling |
| Verify | Check mesh, residuals and conservation | Sensitivity, benchmark and measurement comparisons | V&V, GCI, uncertainty quantification, conservation audits |
| Explore | Contours and engineering values | Probes, integrals, derived fields, comparisons | Custom field expressions, sampling, modal/spectral analysis |
| Deliver | Report and plots | Run provenance and variant comparisons | Evidence packs, audit trails, review/sign-off |

## Interaction principles

1. One guided path; never duplicate terminal and GUI engineering logic.
2. Show the physical intent and units beside the input field.
3. Offer sensible defaults, but identify them as assumptions.
4. Show the next action and why it is required.
5. Keep expert controls expandable, not removed from Basic mode.
6. Distinguish configured intent, generated artifact, verified artifact and physically validated result.
7. Use safe previews and preflight checks before destructive CAD or solver operations.
8. Persist choices in versioned, reviewable project sidecars.
9. Keep full CLI and direct file access available for scripting and automation.
10. Never imply that a successful parser, mesh utility or solver exit code is physical validation.
