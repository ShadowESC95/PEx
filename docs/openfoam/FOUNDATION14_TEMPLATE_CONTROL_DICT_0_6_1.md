# PEx 0.6.1 — Foundation 14 starter-case runtime dictionary

## Defect corrected

The PEx 0.6.0 laminar duct starter included `system/blockMeshDict` but omitted
`system/controlDict`. OpenFOAM utilities initialise the case run-time database
and require `system/controlDict`; consequently `blockMesh` and `checkMesh`
failed before mesh creation/inspection began.

## Correction

The starter now includes a minimal Foundation 14 `system/controlDict` with
`application blockMesh` and mesh-scaffold time/write controls. It is intended
only to initialise mesh utilities. The PEx compiler continues to generate a
separate solver `controlDict` for the newly compiled case, along with
`fvSchemes` and `fvSolution`.

## Existing project copies

The update adds the file to the installed template. It does not modify any
project copied from the earlier 0.6.0 template. Copy the new controlDict into
an existing starter project after installation, after checking that the
project does not already contain one.

No existing CFD source bundle, engineering model, mesh, fields, results, or
migration journal is modified by this update.
