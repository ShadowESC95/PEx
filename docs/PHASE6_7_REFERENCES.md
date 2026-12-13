# Phase 6/7 technical references

These official upstream sources inform the capability catalogue and coupling terminology. Always check the documentation for the exact solver and library version installed on the target machine before relying on a feature.

## Elmer FEM

- Official project repository and overview: <https://github.com/ElmerCSC/elmerfem>
- The project describes Elmer as a multiphysics FEM suite supporting a range of PDE systems including structural mechanics, fluid dynamics, heat transfer and electromagnetics. PEx's current profile remains probe-only; no canonical SIF mapping is implemented.

## Code_Saturne

- Official documentation landing page, with version-specific theory, user and API documentation: <https://code-saturne.org/doc/>
- The capability catalogue should be reconciled with the installed Code_Saturne version and enabled modules; the PEx profile is probe-only in this release.

## preCICE

- Official documentation overview: <https://precice.org/docs>
- Coupling scheme configuration: <https://precice.org/configuration-coupling>
- Mapping configuration: <https://precice.org/configuration-mapping>
- Coupling terminology: <https://precice.org/fundamentals-terminology>

The official documentation describes serial/parallel and explicit/implicit coupling schemes, and mapping methods including nearest-neighbour and nearest-projection. PEx currently stores those selections as metadata; it has not yet implemented participant adapters or preCICE configuration generation.

## Gmsh and physical groups

- Official Gmsh reference manual: <https://gmsh.info/doc/texinfo/>

Physical groups are named groups of geometric entities such as boundaries or material volumes. PEx Phase 4/5 uses these concepts in its CAD/mesh preparation roadmap; generated groups still need solver-specific mapping and tests.

## OpenFOAM

- OpenFOAM Foundation documentation: <https://doc.cfd.direct/openfoam/user-guide-v14>
- The existing PEx OpenFOAM workflow is specifically exercised against Foundation 14 prepared cases. It is not a general model-to-case generator.

## Interpretation rule

An upstream feature page is evidence of an upstream solver/library capability, not evidence that PEx already implements it. PEx capability status is recorded separately in `src/pex/solver/registry.py` and is intentionally conservative.
