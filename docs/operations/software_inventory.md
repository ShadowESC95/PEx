# Local software inventory

Record the actual executable path and version on the target machine; do not assume executable names or GUI bundle paths.

| Component | Role | Detection command (examples) |
|---|---|---|
| OpenFOAM Foundation | Primary CFD | `foamVersion` or inspect sourced environment; `which foamRun` |
| Code_Saturne | Independent CFD | `code_saturne info --version` |
| Elmer FEM | Solid FEM | `ElmerSolver -v` or inspect installed binary help |
| FreeCAD | Parametric CAD | `FreeCAD --version` or GUI About dialog |
| SALOME | Meshing / MED | launch script / About dialog |
| Gmsh | Alternative meshing | `gmsh --version` |
| ParaView | Visualisation | `paraview --version` |
| Blender | Presentation | `blender --version` |
| Bonsai | IFC authoring | inspect Blender add-on version in Blender |

The first platform setup should record what is already installed. It should not install, upgrade or remove any of these packages automatically.
