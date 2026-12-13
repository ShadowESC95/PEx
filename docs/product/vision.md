# Product vision and scope

## Product concept

PEx is a model-centric engineering environment. It should feel like one coherent application even though it delegates numerical work to independent specialist engines.

The main interaction is a Model Builder tree:

- **Project** — identity, units, coordinate frame, source assets and revision.
- **Geometry** — CAD/BIM sources, simplified simulation geometry, named domains and boundaries.
- **Materials** — material properties, temperature dependence and source/provenance.
- **Physics** — fluid flow, heat transfer, solid conduction, porous resistance and later structural/electromagnetic modules.
- **Mesh** — mesh source, regions, groups, quality metrics and solver-specific derivatives.
- **Studies** — steady, transient, parameter sweep, mesh sensitivity and coupled studies.
- **Solvers** — engine, version, configuration, run directory and execution environment.
- **Couplings** — exchanged fields, mapping, time synchronization, iteration scheme and residual/conservation criteria.
- **Results** — time series, field data, derived quantities, validation, plots and reports.

## Initial supported physics

1. Incompressible and buoyant turbulent CFD.
2. Thermal transport in fluids.
3. Solid conduction using FEM.
4. Porous-media momentum resistance.
5. Conjugate heat transfer as the first multi-solver target.

Radiation, structural mechanics, FSI, electrical, acoustics, chemical reaction, fire/smoke and optimisation are future modules. They must not be presented as supported until a solver adapter, data contract and verification suite exist.

## Non-goals for version 0.1

- Replacing the numerical kernels of OpenFOAM, Code_Saturne or Elmer.
- Reimplementing a general PDE solver.
- Automatically converting every CAD/BIM feature into CFD geometry.
- Claiming numerical equivalence with COMSOL.
- Hiding solver-specific settings that materially affect the physics or discretisation.
- Copying or modifying an existing production CFD case by default.
