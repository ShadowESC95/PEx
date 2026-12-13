# Solver and tool adapter capability matrix (initial target)

Legend: **Target** = desired platform capability, not a claim that the adapter is already implemented or that the underlying solver supports every mode.

| Tool | Platform adapter | First responsibility | Later responsibility | Key constraint |
|---|---|---|---|---|
| OpenFOAM Foundation 14 | `openfoam` | probe, register case, validate dictionaries, launch, parse logs, catalogue fields | case generation, preCICE coupling, automation | Preserve Foundation-specific syntax/version behaviour. |
| Code_Saturne | `code_saturne` | probe, create/run registered studies, ingest MED/CGNS/Gmsh and results | independent CFD cross-check, custom coupled bridge | Verify actual installed build/version and available formats before creating a case. |
| Elmer FEM | `elmer` | probe, manage mesh/SIF, launch `ElmerSolver`, parse outputs | solid conduction, thermal stress, field exchange | Keep Elmer body/boundary numbering mapped to platform region IDs. |
| FreeCAD | `freecad` | locate executable, run macro, collect FCStd/STEP exports | parametric geometry controls | CAD source remains editable and authoritative. |
| Bonsai | `bonsai_ifc` | register IFC file and extract metadata | BIM-to-analysis property mapping | IFC object identity must survive simplification. |
| SALOME | `salome` | register study/mesh; run meshing scripts | MEDCoupling field projection | Do not assume one SALOME Python environment is importable from system Python. |
| Gmsh | `gmsh` | generate/import MSH and read physical groups | automated mesh studies | Validate units and group naming. |
| ParaView | `paraview` | launch saved state / pvpython batch script | scripted report and in-situ workflows | Treat render state separately from simulation inputs. |
| Blender | `blender` | launch render script | automated visual reporting | Not solver geometry authority. |

## Coupling readiness

1. **OpenFOAM + preCICE:** first candidate for supported partitioned coupling; build and test the adapter against the exact OpenFOAM Foundation release before enabling it in a production study.
2. **Elmer:** implement file-based field export/import first, then evaluate an API bridge/custom preCICE participant. Mark as experimental until verified.
3. **Code_Saturne:** implement independent CFD execution and field comparison first. Treat two-way coupling as a later custom integration task, not a default feature.
4. **SALOME MEDCoupling:** use for mesh and field transformations when its installed API supports the required mapping. Verify conservation and coverage for every transfer.

No adapter may advertise a capability as available until the automated integration test suite passes for the installed version.
