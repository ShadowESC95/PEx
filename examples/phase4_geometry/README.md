# Phase 4 geometry example

Use an existing project created with `pex model init`, or create one first:

```bash
pex model init ./projects/phase4-demo --name "Phase 4 Demo" --length-m 8 --width-m 6 --height-m 3
pex model add-box ./projects/phase4-demo --name "Server rack" --length-m 0.6 --width-m 1.2 --height-m 2.0 --x-m 2 --y-m 2 --z-m 0
pex model geometry inspect ./projects/phase4-demo
pex model geometry faces ./projects/phase4-demo "Server rack"
pex model geometry select ./projects/phase4-demo --name "Rack front" --geometry "Server rack" --faces y_min
pex model geometry export-gmsh ./projects/phase4-demo
```

Review `geometry/model.geo` in Gmsh before asking it to generate a volume mesh.
