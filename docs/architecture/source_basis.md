# Source basis and implementation notes

This architecture uses the following documented capabilities as its design basis. Check these references again when implementing against the exact locally installed versions.

- COMSOL's Model Builder is an integrated workflow for geometry, materials, physics, computation and evaluation; its Application Builder and Model Manager show the broader integrated-platform pattern. PEx adopts the model-tree workflow concept, not COMSOL's proprietary implementation.
- preCICE describes partitioned multiphysics coupling, field mapping and time-dependent coupling. Its current adapter overview lists OpenFOAM among official adapters; Elmer and Code_Saturne are not listed as official adapters in that overview. Therefore those bridges are platform development work until verified.
- The OpenFOAM-preCICE adapter documentation describes CHT, FSI and fluid-fluid applications and configuration through an OpenFOAM function object. Build/test compatibility with the actual Foundation v14 installation before enabling.
- SALOME MEDCoupling provides mesh and field processing, projection/interpolation and MED persistence. MED is a sensible exchange candidate, not a universal replacement for native solver meshes.
- Code_Saturne documents MED, CGNS and Gmsh mesh input among supported formats. Verify the installed Code_Saturne build and its configuration.
- OpenFOAM Foundation v14 uses its native case directory conventions (`constant`, `system` and time directories); adapter code should preserve them.
- Elmer workflows commonly use `ElmerGrid` for mesh conversion and `ElmerSolver` with SIF input. The adapter must keep body/boundary IDs mapped to stable platform region IDs.
- FreeCAD supports Python scripting/macros; ParaView exposes Python scripting and Catalyst for analysis/visualisation pipelines.

The scaffold deliberately does not claim that every tool can be coupled directly to every other tool. Compatibility must be established by an adapter integration test and conservation/verification evidence.
