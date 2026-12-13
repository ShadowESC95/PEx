# Platform architecture

## 1. Architectural style

Use a **modular monolith with plugin adapters** for the first releases. A single Python application owns project state and workflow orchestration. Solver processes remain separate OS processes. Do not introduce microservices until there is a measured need for remote/HPC execution or multi-user collaboration.

```text
                  PEx Desktop / CLI / API
                              |
                      Project Model Builder
                              |
      +-----------------------+------------------------+
      |                       |                        |
  Model Registry         Workflow DAG            Results Catalogue
      |                       |                        |
  Geometry / Mesh       Execution Manager        Field & Metadata Store
  Materials / Physics        |                        |
  Studies / Couplings   Solver Adapter Interface      |
                              |                        |
             +----------------+----------------+       |
             |                |                |       |
          OpenFOAM        Code_Saturne         Elmer FEM
             |                |                |       |
             +----------------+----------------+-------+
                              |
                     Mapping / Coupling Layer
                     (preCICE or validated bridge)
                              |
                 ParaView / plots / report export
```

## 2. Layer responsibilities

### User interaction

- Desktop GUI: PySide6, with a Model Builder tree, property editor, study configuration, run monitor and results browser.
- CLI: `PEx project validate`, `solver probe`, `case register`, `study run`, `results catalogue`.
- Optional API: FastAPI only after the local desktop workflow is stable.

### Project and model core

- Owns the project manifest and typed domain objects.
- Tracks immutable source assets and generated derivatives by content hash.
- Stores SI units internally; supports display-unit conversion.
- Enforces a single declared global coordinate frame and explicit transforms.
- Stores named regions (domains, boundaries, edges, points) separately from solver-specific region IDs.

### Workflow orchestration

- Represents each task as a DAG node: geometry import, mesh generation, validation, solver preparation, solve, mapping, coupling iteration, post-processing and report generation.
- Captures command, executable path, environment, solver version, start/end time, exit code and log locations.
- Runs solvers as subprocesses initially; supports MPI launcher configuration without embedding MPI logic in the core.
- Does not silently modify an existing solver case. Create a derived working copy or explicit generated case when modification is required.

### Solver adapters

Each adapter implements capability discovery, input validation, case preparation, execution, status/log parsing, field export and result metadata. Capabilities are declared, not inferred from a solver name. Example: steady CFD, transient CFD, heat transfer, porous media, CHT, MPI, restart support.

### Coupling and field mapping

- Field contract records name, physical meaning, dimensions, SI unit, scalar/vector/tensor rank, mesh association (node/cell/face/integration point), coordinate frame, time stamp and mesh identity.
- Mapping contract records source and destination meshes, mapping method, coverage, conservation diagnostics and interpolation error.
- Coupled runs must declare exchanged fields, direction, time window, coupling step, iteration scheme and convergence criteria.
- A coupling run must fail closed if units, orientation, mesh identity or field association are ambiguous.

### Data and results

- Preserve each solver's native case and raw output.
- Maintain a platform-level catalogue of metadata and derived results; do not force all solvers into one native file layout.
- Use CSV/JSON for compact tabular metadata, VTK-family formats for visualisation interchange, MED for workflows where it is a useful shared mesh/field container, and HDF5 for internal indexed arrays only after the schema is defined.
- Record raw-data lineage and derived-data transformations.

## 3. Geometry, mesh and coordinate system

- FreeCAD is the parametric engineering CAD source.
- Bonsai/IFC carries building object and asset metadata; it is not the primary CFD mesher.
- Blender is for visual communication, not authoritative solver geometry.
- SALOME is the preferred mesh preparation route where MED region groups and mesh operations are useful; Gmsh is an alternative mesher.
- Platform named regions are the stable IDs. Adapter exporters map them to each solver's patch, zone, group or physical-volume IDs.
- Existing data-centre project frame: X room length, Y vertical, Z depth; room dimensions 10 m × 3 m × 5 m. Treat this as a project-specific transform, not a universal application coordinate convention.

## 4. Data exchange strategy

| Source / target | Initial route | Notes |
|---|---|---|
| FreeCAD → platform | STEP + geometry metadata; native FCStd retained | Keep native CAD as source of truth. |
| Bonsai → platform | IFC + property-set extraction | Preserve GUIDs and IFC classes. |
| SALOME → platform | MED mesh and named groups | MED is a strong shared route for mesh/field workflows. |
| Gmsh → platform | MSH plus physical-group map | Convert only where required by target solver. |
| Platform → OpenFOAM | generated or staged OpenFOAM case | Preserve the OpenFOAM case structure and dictionaries. |
| Platform → Code_Saturne | MED/CGNS/Gmsh as supported by installed build | Export solver-specific setup separately. |
| Platform → Elmer | Elmer mesh directory + SIF; Gmsh conversion via ElmerGrid where applicable | Keep Elmer-specific body/boundary IDs mapped to stable platform region IDs. |
| Solver → results | native outputs plus export adapter | Store metadata and field association with every export. |
| OpenFOAM ↔ other solver | preCICE where adapter coverage is verified; otherwise tested staged exchange/custom bridge | Do not assume Elmer or Code_Saturne has an official preCICE adapter. |
| Results → ParaView | native readers / VTK / XDMF/appropriate interchange | ParaView is the scientific visualisation front-end. |
| Results → Blender | selected surfaces, geometry and baked visual assets | Presentation layer only. |

## 5. Runtime and reproducibility

Every run captures:

- project revision and manifest hash;
- geometry and mesh hashes;
- solver executable, version and build information;
- relevant dictionaries/SIF/solver settings;
- environment variables and MPI launcher;
- input data hashes;
- run command and logs;
- convergence history and conservation checks;
- exported fields and their metadata.

A run is reproducible only when its input assets and solver environment can be identified. The application must not claim bitwise reproducibility across different compilers, hardware, MPI decompositions or solver versions without evidence.
