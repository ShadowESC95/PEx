# PEx Advanced Product Roadmap and Technical Trajectory

**Product:** PEx - Physics/Engineering Computer-Aided  
**Document type:** Advanced technical product roadmap  
**Baseline:** Phase 4 parametric geometry workbench; Phase 4.1/5 CAD and meshing foundation  
**Planning method:** Dependency- and acceptance-gate driven. Dates are intentionally not promised.

## 1. Product destination

PEx is intended to become an open, solver-neutral engineering environment for defining, preparing, executing, coupling, verifying and exploring multiphysics simulation projects. It should not rewrite mature solvers. It should coordinate them through explicit, capability-aware adapters and a common engineering data model.

The end-to-end user journey is:

1. Define the engineering question, objectives, operating envelope, constraints and acceptance criteria.
2. Build or import geometry and equipment; identify computational domains and named boundaries.
3. Define materials, governing equations, constitutive models, sources and physical coupling.
4. Construct and inspect solver-appropriate meshes.
5. Map the engineering model to one or more solver configurations, inspect the mapping, then execute.
6. Verify mesh, convergence, conservation, numerical sensitivity and validation evidence.
7. Explore 3D fields, slices, vectors, streamlines, probes, time histories and comparative studies.
8. Deliver reproducible reports, data, model provenance and a portable project package.

The same stage model must drive the terminal and desktop. Basic users receive guided questions, defaults, explanation and blockers. Advanced users see engineering detail. Expert users can access equations, discretisation, coupling, solver dictionaries and automation without leaving the platform.

## 2. Product principles

### 2.1 Solver-neutral core, solver-specific truth

The core owns engineering intent, identifiers, units, relationships, provenance, workflow state and validation rules. It does not pretend that all solvers share identical models or numerical semantics. Adapter capability descriptors must declare supported physics, formulations, boundary conditions, mesh formats/elements, parallel modes, restart behaviour, coupling and result fields.

### 2.2 Explicit mapping before execution

Every solver handoff should create a reviewable mapping record: canonical quantity -> solver field/dictionary entry -> unit/dimension -> region/patch -> transformation -> evidence. Unsupported concepts should block or warn; no silent approximation.

### 2.3 Separation of intent, generated artefacts and observations

Keep three linked but separate data classes:

- **Engineering intent:** geometry, material, physics, boundary and study definitions.
- **Generated artefacts:** imported/healed CAD, mesh, solver case, coupling configuration, scripts and execution package.
- **Observed evidence:** logs, residuals, mesh checks, balances, validation, field data, plots and reports.

Each generated artefact records the exact input revision and tool versions from which it was produced.

### 2.4 Reproducibility and traceability

Every change to geometry, physics, mesh or solver configuration should create a model revision or content digest. Every run records source revision, software versions, hardware, MPI configuration, executable paths, environment, solver settings, mesh fingerprint, start/end times and output hashes where practical.

### 2.5 Honest verification

A process returning exit code zero is not proof of convergence; convergence is not proof of conservation; conservation is not proof of model correctness; and a visually plausible contour is not validation. PEx must preserve those distinctions throughout the GUI and report language.

## 3. Target architecture

### 3.1 Presentation layer

- Qt desktop shell with fewer top-level stages and deeper workspaces.
- Terminal wizard sharing stage schema, prompts, validation and project services.
- Optional project automation API/SDK after the local contracts stabilise.
- Basic, Advanced and Expert profiles alter disclosure and guidance, not the underlying model.

### 3.2 Canonical engineering layer

- Versioned Pydantic/JSON Schema models.
- SI-unit naming and dimensional checks.
- Geometry assets, topology references and named selections.
- Equipment/assembly/component graph.
- Materials and temperature/pressure dependent property tables.
- Physical regions, boundary/interface conditions and sources.
- Physics equations, constitutive closures, discretisation intent and coupling graph.
- Mesh intent, refinement regions, wall treatment and mesh evidence.
- Solver plans and capability-checked adapter mappings.
- Verification plans, acceptance criteria and provenance.

### 3.3 Asset and artefact services

- CAD import/healing and topology identity service.
- Meshing adapters and mesh metadata inspector.
- Solver project generation, execution manager and restart service.
- Coupling coordinator.
- Results index, field metadata and derived engineering measures.
- Report generator and reproducibility packager.

### 3.4 Adapter contract

Each adapter supplies a machine-readable descriptor and an implementation of a stable interface:

- `probe()` - executable, version, libraries, parallel runtime and capabilities.
- `capabilities()` - supported physics, models, BCs, mesh formats, field locations and limitations.
- `validate_mapping()` - report missing/incompatible inputs before writing case files.
- `prepare()` - create an isolated generated case with manifest and mapping record.
- `run()` / `monitor()` / `cancel()` - lifecycle management, progress and process state.
- `collect()` - logs, residuals, convergence, fields and solver metrics.
- `restart()` - supported restart policy and required fields.
- `verify()` - solver-specific checks; this supplements, not replaces, project V&V.

Adapters are versioned independently from the canonical model. A solver upgrade must pass adapter compatibility and regression tests before the default capability descriptor changes.

## 4. Phase 4.1 - CAD import, assemblies and topology

### Objective

Move from primitive-only parametric geometry to interoperable CAD assets with traceable topology and explicit engineering selections.

### Work packages

**4.1-A - CAD asset lifecycle**
- STEP, IGES and BREP import through an OpenCASCADE-based kernel.
- Source hash, source format, explicit unit scale, asset metadata, import log and tool version.
- Assembly/component tree with placement transforms, visibility, suppression and source links.
- Healing and sewing settings are explicit; the original source is retained.

**4.1-B - Topology inspection and identity**
- Enumerate solids, shells, faces, wires, edges and vertices.
- Persist stable PEx selection descriptors using geometric and topological fingerprints, not raw transient face indexes.
- Resolve names after healing/Boolean operations and report stale/ambiguous selections.
- Preserve CAD labels/colors where available, while allowing engineering override.

**4.1-C - Boolean and defeaturing operations**
- Fuse, cut, intersect and fragment operations with parameterised operation history.
- Retain parent-child provenance and a reviewable operation graph.
- Provide defeaturing/tolerance tools with before/after topology counts and geometric deviation report.
- Separate solid geometry from fluid-volume extraction; an envelope is not automatically a solver-ready fluid volume.

**4.1-D - Named engineering selections**
- Named volumes for domains and materials.
- Named faces for inlets, outlets, walls, fans, openings, interfaces and heat-transfer surfaces.
- Named edges/points for structural loads, supports, probes and mesh controls.
- Boundary selections resolve to mesh physical groups and then to solver patch IDs with provenance.

### Acceptance gate
- Round-trip representative STEP/IGES assets without destructive modification of source.
- Repeated import yields comparable topology inventory and unit-correct bounding boxes.
- Boolean operation history is reproducible and undoable at the project level.
- Named selections either resolve uniquely or produce an explicit mapping error; no silent fallback to a face number.
- Complex sample assemblies have documented limitations and automated regression geometry checks.

## 5. Phase 5 - Meshing workbench

### Objective

Make mesh preparation a first-class, solver-aware process, not a single global size command.

### Work packages

**5-A - Mesh intent and sizing fields**
- Global size, minimum/maximum bounds, curvature and proximity sizing.
- Local boxes, cylinders, distance-to-surface refinement and region-based sizing.
- Feature-size protection and narrow-gap diagnostics.
- Mesh size growth constraints and transition metrics.

**5-B - Boundary-layer and wall resolution**
- First-cell height, target y-plus, layer count, growth ratio, total thickness, collision handling and coverage.
- Separate 2D boundary-layer fields from true 3D prism-layer generation.
- 3D paths should use a verified layer-capable backend (for example snappyHexMesh or an appropriate SALOME/SMESH workflow) rather than labelling a tetra mesh as layered.
- Provide y-plus design estimates only when fluid properties, flow scales and wall treatment are specified; mark them as estimates until solver results exist.

**5-C - Mesh engine adapters**
- Gmsh/OpenCASCADE for CAD-derived tetrahedral and supported hybrid workflows.
- SALOME/SMESH for CAD and mesh workflows that require its geometry and mesh modules.
- OpenFOAM snappyHexMesh for CFD-focused castellated, snapped and layer addition workflows.
- Imported mesh validation and conversion through ElmerGrid and Code_Saturne mesh preprocessing as needed.
- Engine selection depends on element type, topology, physical group mapping, wall treatment and solver compatibility.

**5-D - Inspection and quality**
- Element/node counts and element-type inventory.
- Aspect ratio, skewness, Jacobian/warpage and solver-specific non-orthogonality metrics where a backend provides them.
- Boundary-layer coverage and first/last layer thickness.
- Connected components, negative/zero volume, duplicate/isolated entities, non-manifold regions and physical group coverage.
- Visual mesh inspection, cut planes, boundary groups and quality heat maps.

**5-E - Mesh sensitivity and versioning**
- Coarse/medium/fine mesh families generated from a single mesh intent.
- Quantities of interest compared across mesh levels.
- Cell-count/cost/error trends and stopping criteria.
- Mesh fingerprint and mesh-to-solver conversion provenance.

### Acceptance gate
- Each mesh backend provides mesh file, version, physical groups, units, topology mapping and machine-readable quality report.
- A solver compatibility check passes for element types, patch names, region labels and boundary associations.
- Wall-layer requests are either demonstrably generated or explicitly unmet.
- Grid-independence reports show the chosen quantities of interest and remaining uncertainty.

## 6. Phase 6 - Physics workbench and equation system

### Objective

Move from selecting broad physics labels to configuring actual governing equations, constitutive models and coupling assumptions.

### Physics domains

Initial supported domains should be selected by verification coverage, not marketing breadth:

- Fluid flow: incompressible, low-Mach and compressible formulations; laminar/turbulent; steady/transient; multiphase where supported.
- Heat transfer: solid conduction, fluid energy, conjugate heat transfer, radiation and thermal contact.
- Species transport: passive scalars, advection-diffusion, species/mixtures and reaction where supported.
- Porous media: Darcy and Darcy-Forchheimer with directional coefficients and source conventions.
- Structural mechanics: small-strain linear elasticity first, then nonlinear/contact and thermal stress.
- Electromagnetics: electrostatic, magnetostatic and frequency-domain modules based on Elmer capability.
- Acoustics and additional modules only after field/unit contracts exist.

### Equation and material system

- Equation registry contains conservation law, state variables, coefficients, constitutive closures and source terms.
- Every model has applicability range, assumptions, units, reference state, solver availability and verification benchmark.
- Material library stores source, revision, temperature/pressure dependence, uncertainty and interpolation method.
- User-defined expressions are typed and dimension-checked; arbitrary code is isolated, versioned and clearly marked expert-only.

### Coupling graph

- Nodes represent physics regions/solver participants.
- Edges define transferred data, source/target mesh, spatial mapping, temporal coupling, units and conservative/non-conservative intent.
- Validate that data is available at required locations (cell, face, node or quadrature point).
- Detect algebraic loops, inconsistent time steps, unsupported data maps and incompatible region interfaces.

### Acceptance gate
- Benchmark each equation model against analytical, manufactured or trusted reference cases.
- Dimensional consistency and source-term sign tests.
- Material interpolation tests and provenance.
- Mapping review for each solver formulation.
- No coupling runs until the interface fields, mesh connectivity and convergence scheme are verified.

## 7. Phase 7 - Solver integration

### Initial integration order

**7-A - OpenFOAM Foundation**
- Preserve Foundation/ESI distinctions; do not use a generic version label.
- Capability descriptor by major version and solver module.
- Map fluid/thermal/porous regions, patch types, initial fields, schemes, fvSolution and function objects.
- Generate isolated case copies, inspect before run, monitor residuals and continuity, collect fields and engineering quantities.

**7-B - Elmer FEM**
- Map supported equation systems, materials, boundary conditions and region groups to SIF concepts.
- Integrate ElmerGrid mesh conversion and element/physical group compatibility.
- Distinguish coupled equation sets within Elmer from co-simulation with an external solver.

**7-C - Code_Saturne**
- Map finite-volume fluid and thermal models, mesh preprocessing, boundary zones and case setup.
- Record supported discretisation, turbulence, scalar and parallel options per version.
- Capture calculation logs, residuals and solver-specific verification.

### Shared adapter features
- Executable discovery and version probing.
- Capability matrix and strict validation.
- Input deck preview/diff and human approval.
- Run state, CPU/RAM/MPI allocation, cancellation and restart.
- Logs, structured metrics, errors and field readers.
- Integration tests with small deterministic test cases and longer benchmarks in scheduled CI.

### Acceptance gate
- At least one representative single-physics case per supported adapter runs from a PEx project without hand-editing generated input.
- Generated case can be reopened in the native solver tools.
- Outputs parse and are compared to reference values within documented tolerances.
- Adapter tests pin exact solver versions and preserve generated input on failure.

## 8. Phase 8 - Results, verification and reporting

### Results data model

- Field metadata: name, units, dimensions, location, tensor rank, coordinate frame, time values, mesh fingerprint and region/patch scope.
- Data readers are adapter-owned, but expose a common query/selection layer.
- Large result data should be streamed or indexed rather than copied into the PEx process.

### Native exploration workspace

- 3D volume/surface rendering, slices, clip, threshold, contour, glyphs, streamlines, pathlines and probes.
- Time controls, animations, derived fields and region filters.
- XY/time-history, XY plot, histograms, profiles, surface/line integrations, tables and comparative plots.
- Side-by-side parameter variants and uncertainty bands where data supports them.
- Export images, CSV, VTK-family data and report-ready figures.

### Verification and validation

- Code verification: solver algorithm and implementation evidence.
- Solution verification: iterative convergence, conservation, mesh/time-step refinement and numerical uncertainty.
- Model validation: comparison against experiments or accepted reference data with uncertainty.
- Engineering acceptance: pass/fail criteria with tolerance, provenance and responsible reviewer.

### Acceptance gate
- Every visualisation links to source field metadata and run ID.
- Derived metrics include formula, units, selection, time and sign convention.
- Report exports all assumptions, model/mesh/run revisions, solver versions, verification status and limitations.
- A report distinguishes verified, passed, not evaluated and failed criteria.

## 9. Phase 9 - Studies, optimisation and HPC

### Parametric studies
- Parameter graph with units, valid ranges, dependencies and immutable variant definitions.
- Local sweeps, design of experiments, Latin hypercube and adaptive sampling.
- Cache artefacts by content hash where reproducible.
- Fail-fast validation, resumable queues, retry classification and result aggregation.

### Optimisation and uncertainty
- Single and multi-objective methods, constraints, Pareto fronts and trade-off visualisation.
- Sensitivity and uncertainty propagation.
- Surrogate models only with training domain, validation error and applicability labels.
- Robust design and tolerance studies where appropriate.

### HPC and remote execution
- Scheduler adapter contract (Slurm first; PBS/LSF later if public demand warrants).
- Remote execution agent with signed project manifest, staged inputs and streamed logs.
- CPU/MPI/GPU resource request validation against solver capability; never infer GPU support from hardware presence.
- Checkpoint/restart, job array, licence token and filesystem policy handling.
- Result manifests, checksums and safe collection.

### Acceptance gate
- Local and remote execution share the same run manifest and results schema.
- Failed jobs are resumable without corrupting completed variants.
- Optimisation history is reproducible, constraints are evaluated consistently and best-design claims are supported by converged/verified runs.

## 10. Solver and tool ecosystem strategy

| Tool | PEx role | Integration strategy |
|---|---|---|
| Gmsh | CAD-aware geometry and mesh generation | OpenCASCADE import, .geo/API mapping, physical groups, MSH reader and consistency checks |
| SALOME | Geometry/mesh platform | Python study orchestration, GEOM/SMESH operations, groups and mesh quality adapter |
| OpenFOAM Foundation | CFD and selected multiphysics | Versioned case writer, capabilities, mesh converter, execution and field results adapter |
| Elmer FEM | Finite-element multiphysics | SIF model writer, ElmerGrid conversion, equation/solver module mapping and result reader |
| Code_Saturne | Finite-volume CFD | Case/mesh preprocessing adapter, physics capability mapping and result reader |
| preCICE | Coupling coordination | Participant/data/mesh/coupling scheme builder plus solver-adapter participants |
| ParaView/VTK | 3D results and scientific visualisation | Embedded or external results layer; shared field metadata and saved state |

The integration strategy should reuse mature solver and visualisation capabilities while retaining PEx ownership of project intent, provenance, workflow, interoperability and engineering review.

## 11. Verification strategy and evidence ladder

1. Unit tests for schema, units, geometric formulas, adapter mapping and parsers.
2. Contract tests for all adapters and mesh/field metadata.
3. Geometry regression tests for CAD import, healing, Boolean output, volume and topology signatures.
4. Mesh tests for counts, connectedness, element quality, boundary coverage and solver conversion.
5. Solver benchmark tests for exact tool version and controlled environment.
6. Conservation and manufactured-solution tests.
7. Grid/time-step convergence and uncertainty assessment.
8. Experimental validation with provenance and uncertainty.
9. Reproducibility tests across clean environments and supported operating systems.

Every test result has level, scope, tool version, input hash, result hash and acceptance tolerance.

## 12. Public open-source release trajectory

Before a public 1.0 release:

- Code licence selected: GPL-3.0-or-later (SPDX). Review dependency compatibility before distributing binaries.
- Produce third-party licence notices for Qt/PySide, CAD/mesh libraries, solver integrations and bundled assets.
- Add a contributor guide, code of conduct, security reporting policy, release notes and governance process.
- Keep all optional solver dependencies optional; the core install must not require every solver.
- Provide reproducible environment files and CI on Linux, Windows and macOS where the dependency stack permits.
- Maintain a public capability matrix: supported, experimental, planned and unsupported by solver version.
- Require benchmark case licences and source-data provenance before merging examples.

## 13. Milestone sequence and gates

| Gate | Deliverable | Exit condition |
|---|---|---|
| G4.1 | CAD import/topology | Imported assets, unit scale, healing, Boolean history and selection review are reproducible |
| G5 | Mesh workbench | Local sizing, 3D wall-layer path, quality report and solver mesh mapping are validated |
| G6 | Physics workbench | Equation/material registry, dimensional checking and selected equation benchmarks pass |
| G7 | Solver adapters | OpenFOAM, Elmer and Code_Saturne have versioned capability and execution contracts |
| G8 | Results/V&V | Field visualisation, derived metrics, verification evidence and report lineage pass tests |
| G9 | Studies/HPC | Reproducible parametric queues, optimisation and remote job lifecycle are validated |
| R1.0 | Public stable release | Compatibility policy, licensing, docs, CI, benchmark suite and user support process are in place |

No phase should be declared complete solely because a GUI screen or command exists. It is complete only when the corresponding exit conditions, regression tests and engineering evidence are present.

## 14. Current implementation boundary

At the Phase 4 baseline, PEx has a Python backend, terminal interface, shared engineering model, parametric box/cylinder geometry, semantic face descriptors, Gmsh `.geo` export and a Qt geometry workbench. The Phase 4.1/5 foundation package adds CAD asset import/manifest, explicit Boolean recipe generation, Gmsh mesh profile, local refinement boxes, mesh generation and Gmsh consistency inspection.

Not yet implemented by this foundation: full CAD assembly transformations, persistent topology fingerprints, automatic fluid-volume extraction, robust named face remapping after Boolean operations, 3D prism boundary layers, solver-specific mesh-quality acceptance, equation-aware physics configuration, the full OpenFOAM/Elmer/Code_Saturne adapter suite, preCICE coupling, native field visualisation, optimisation or HPC scheduling.

This distinction is intentional. It keeps the public product credible and protects engineering users from feature claims that exceed the implementation.

## 15. External technical references

- Gmsh reference manual, geometry/OpenCASCADE, command line and mesh size fields: https://gmsh.info/doc/texinfo/gmsh.html
- Gmsh command-line consistency check (`-check`) and geometry output (`-0`): https://gmsh.info/doc/texinfo/gmsh.pdf
- preCICE configuration basics and serial/parallel explicit/implicit coupling: https://precice.org/docs/configuration/basics/coupling/
- preCICE configuration structure (data, meshes, participants, communication and coupling schemes): https://precice.org/docs/configuration/basics/introduction/
- OpenFOAM Foundation 14 release notes: https://openfoam.org/release/14/
- Code_Saturne numerical methods and versioned documentation: https://code-saturne.org/en/learning/features-numericalmethods and https://code-saturne.org/doc/
- Elmer FEM official repository and solver scope: https://github.com/ElmerCSC/elmerfem
- ParaView documentation on rendering views, slice views and chart views: https://docs.paraview.org/en/latest/UsersGuide/displayingData.html

External tool capabilities and versions change. The adapter descriptor and compatibility tests, rather than a static product claim, are the source of truth at runtime.

## Technical references

See `docs/TECHNICAL_REFERENCES.md` for official Gmsh, OpenFOAM, preCICE, Elmer and ParaView documentation used to ground the meshing, solver, coupling and visualisation design. These describe upstream tool capabilities; they are not claims of PEx integration.
