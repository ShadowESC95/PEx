// P.I.E parametric geometry export
// OpenCASCADE solids from the solver-neutral engineering model.
// Review geometry, Boolean interfaces and physical groups before meshing.
// Solids remain separate; this export does not Boolean-fragment intersecting bodies.
SetFactory("OpenCASCADE");
Geometry.OCCBoundsUseStl = 1;
Mesh.MeshSizeMin = 0.025;
Mesh.MeshSizeMax = 0.25;
Mesh.MshFileVersion = 4.1;

Box(1) = {0, 0, 0, 18, 12, 4}; // Computational envelope

Box(2) = {2, 2, 0, 0.6, 1.2, 2}; // Server rack R01

Cylinder(3) = {9, 0.5, 2.5, 0, 0.5, 0, 0.3}; // Supply fan F01

Physical Surface("P.I.E / all model surfaces", 1000) = {Surface{:}};

Physical Volume("Unassigned / Computational envelope", 1001) = {1};
Physical Volume("Unassigned / Server rack R01", 1002) = {2};
Physical Volume("Unassigned / Supply fan F01", 1003) = {3};


// Generate a 3D mesh with: gmsh -3 <this-file> -format msh4 -o model.msh
// P.I.E has not certified mesh quality or solver compatibility.
